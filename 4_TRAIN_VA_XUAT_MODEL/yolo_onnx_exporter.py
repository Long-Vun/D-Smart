import zipfile, pickle, io, math
import numpy as np
import onnxruntime as ort

# Minimal ONNX Protobuf wire-format encoder (zero external dependencies beyond numpy)
def _varint(v):
    out = bytearray()
    v = int(v) & 0xFFFFFFFFFFFFFFFF
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)

def _tag(field_num, wire_type):
    return _varint((field_num << 3) | wire_type)

def _bytes_field(field_num, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return _tag(field_num, 2) + _varint(len(data)) + data

def _int64_field(field_num, v):
    return _tag(field_num, 0) + _varint(v)

def _float_field(field_num, v):
    import struct
    return _tag(field_num, 5) + struct.pack("<f", float(v))

def make_tensor_proto(name, arr):
    # TensorProto: dims(1, repeated int64), data_type(2, int32: 1=FLOAT, 7=INT64), name(8, string), raw_data(9, bytes)
    if arr.dtype == np.int64:
        dtype_code = 7
        raw = arr.astype("<i8").tobytes()
    else:
        dtype_code = 1
        raw = arr.astype("<f4").tobytes()
    buf = bytearray()
    for d in arr.shape:
        buf += _int64_field(1, int(d))
    buf += _int64_field(2, dtype_code)
    buf += _bytes_field(8, name)
    buf += _bytes_field(9, raw)
    return bytes(buf)

def make_attr_ints(name, ints):
    # AttributeProto: name(1), ints(8, repeated int64), type(20: 7=INTS)
    buf = bytearray(_bytes_field(1, name))
    for v in ints:
        buf += _int64_field(8, int(v))
    buf += _int64_field(20, 7)
    return bytes(buf)

def make_attr_int(name, v):
    # AttributeProto: name(1), i(3, int64), type(20: 2=INT)
    return _bytes_field(1, name) + _int64_field(3, int(v)) + _int64_field(20, 2)

def make_attr_float(name, v):
    # AttributeProto: name(1), f(2, float), type(20: 1=FLOAT)
    return _bytes_field(1, name) + _float_field(2, float(v)) + _int64_field(20, 1)

def make_attr_string(name, s):
    # AttributeProto: name(1), s(4, bytes), type(20: 3=STRING)
    return _bytes_field(1, name) + _bytes_field(4, s) + _int64_field(20, 3)

def make_node_proto(op_type, inputs, outputs, name="", attrs=()):
    # NodeProto: input(1), output(2), name(3), op_type(4), attribute(5)
    buf = bytearray()
    for i in inputs:
        buf += _bytes_field(1, i)
    for o in outputs:
        buf += _bytes_field(2, o)
    if name:
        buf += _bytes_field(3, name)
    buf += _bytes_field(4, op_type)
    for a in attrs:
        buf += _bytes_field(5, a)
    return bytes(buf)

def make_value_info_proto(name, elem_type, shape):
    # ValueInfoProto: name(1), type(2 -> TypeProto: tensor_type(1 -> Tensor: elem_type(1), shape(2 -> TensorShapeProto: dim(1 -> Dimension: dim_value(1)))))
    shape_buf = bytearray()
    for d in shape:
        dim_buf = _int64_field(1, int(d))
        shape_buf += _bytes_field(1, dim_buf)
    tensor_type_buf = _int64_field(1, int(elem_type)) + _bytes_field(2, shape_buf)
    type_buf = _bytes_field(1, tensor_type_buf)
    return _bytes_field(1, name) + _bytes_field(2, type_buf)

def make_model_proto(nodes, initializers, inputs, outputs, opset=13):
    # GraphProto: node(1), name(2), initializer(5), input(11), output(12)
    g = bytearray()
    for n in nodes:
        g += _bytes_field(1, n)
    g += _bytes_field(2, "yolo11n_graph")
    for init in initializers:
        g += _bytes_field(5, init)
    for inp in inputs:
        g += _bytes_field(11, inp)
    for out in outputs:
        g += _bytes_field(12, out)
    # OperatorSetIdProto: domain(1), version(2)
    opset_buf = _bytes_field(1, "") + _int64_field(2, int(opset))
    # ModelProto: ir_version(1)=8, graph(7), opset_import(8)
    m = _int64_field(1, 8) + _bytes_field(7, g) + _bytes_field(8, opset_buf)
    return bytes(m)

class DummyObj:
    def __init__(self, *args, **kwargs): pass
    def __setstate__(self, state): self.state = state
def rebuild_tensor(storage, storage_offset, size, stride, requires_grad, backward_hooks):
    return {"storage": storage, "offset": storage_offset, "shape": tuple(size)}
def rebuild_parameter(data, requires_grad, backward_hooks): return data

class TorchUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if module == "collections" and name == "OrderedDict":
            from collections import OrderedDict
            return OrderedDict
        if module == "torch._utils" and name == "_rebuild_tensor_v2": return rebuild_tensor
        if module == "torch._utils" and name == "_rebuild_parameter": return rebuild_parameter
        if module == "builtins": return getattr(__builtins__, name)
        class NamedDummy(DummyObj):
            _mod = module; _name = name
        return NamedDummy
    def persistent_load(self, pid): return ("STORAGE", pid[1]._name, pid[2], pid[4])

def convert_yolo_pt_to_onnx(pt_path, onnx_path, include_neck_outputs=False):
    with zipfile.ZipFile(pt_path, "r") as zf:
        ckpt = TorchUnpickler(io.BytesIO(zf.read("best/data.pkl"))).load()
        def load_arr(t_dict):
            _, stype, key, _ = t_dict["storage"]
            raw = zf.read(f"best/data/{key}")
            dt = np.float16 if stype == "HalfStorage" else (np.int64 if stype == "LongStorage" else np.float32)
            arr = np.frombuffer(raw, dtype=dt).astype(np.float32)
            off = t_dict["offset"]
            sh = t_dict["shape"]
            cnt = int(np.prod(sh)) if sh else 1
            return arr[off:off+cnt].reshape(sh)

        seq = ckpt["model"].state["_modules"]["model"].state["_modules"]
        nodes = []
        inits = []
        cnt = [0]
        def uid(p):
            cnt[0] += 1
            return f"{p}_{cnt[0]}"

        def add_const(name_hint, arr):
            nm = uid(name_hint)
            inits.append(make_tensor_proto(nm, arr))
            return nm

        def add_conv_bn_act(mod, x_in, pfx):
            st = mod.state
            mods = st["_modules"]
            conv_m = mods["conv"]
            bn_m = mods["bn"]
            act_m = mods.get("act")
            cst = conv_m.state
            bst = bn_m.state
            w = load_arr(cst["_parameters"]["weight"])
            b_conv = cst["_parameters"].get("bias")
            b_conv = load_arr(b_conv) if b_conv is not None else np.zeros(w.shape[0], dtype=np.float32)

            gw = load_arr(bst["_parameters"]["weight"])
            gb = load_arr(bst["_parameters"]["bias"])
            rm = load_arr(bst["_buffers"]["running_mean"])
            rv = load_arr(bst["_buffers"]["running_var"])
            eps = float(bst.get("eps", 1e-3))

            scale = gw / np.sqrt(rv + eps)
            w_fused = w * scale.reshape(-1, 1, 1, 1)
            b_fused = (b_conv - rm) * scale + gb

            w_nm = add_const(f"{pfx}_w", w_fused)
            b_nm = add_const(f"{pfx}_b", b_fused)
            c_out = uid(f"{pfx}_conv")
            ks = cst["kernel_size"]
            st_d = cst["stride"]
            pad = cst["padding"]
            grp = cst["groups"]
            attrs = [
                make_attr_ints("kernel_shape", ks),
                make_attr_ints("strides", st_d),
                make_attr_ints("pads", [pad[0], pad[1], pad[0], pad[1]]),
                make_attr_int("group", grp),
            ]
            nodes.append(make_node_proto("Conv", [x_in, w_nm, b_nm], [c_out], name=c_out, attrs=attrs))
            act_name = getattr(act_m, "_name", type(act_m).__name__)
            if act_name == "SiLU":
                s_out = uid(f"{pfx}_sig")
                a_out = uid(f"{pfx}_silu")
                nodes.append(make_node_proto("Sigmoid", [c_out], [s_out]))
                nodes.append(make_node_proto("Mul", [c_out, s_out], [a_out]))
                return a_out
            return c_out

        def add_plain_conv(conv_m, x_in, pfx):
            cst = conv_m.state
            w = load_arr(cst["_parameters"]["weight"])
            b = load_arr(cst["_parameters"]["bias"])
            w_nm = add_const(f"{pfx}_w", w)
            b_nm = add_const(f"{pfx}_b", b)
            c_out = uid(f"{pfx}_conv")
            ks = cst["kernel_size"]
            st_d = cst["stride"]
            pad = cst["padding"]
            grp = cst["groups"]
            attrs = [
                make_attr_ints("kernel_shape", ks),
                make_attr_ints("strides", st_d),
                make_attr_ints("pads", [pad[0], pad[1], pad[0], pad[1]]),
                make_attr_int("group", grp),
            ]
            nodes.append(make_node_proto("Conv", [x_in, w_nm, b_nm], [c_out], name=c_out, attrs=attrs))
            return c_out

        def add_bottleneck(mod, x_in, pfx):
            mods = mod.state["_modules"]
            y = add_conv_bn_act(mods["cv1"], x_in, f"{pfx}_cv1")
            y = add_conv_bn_act(mods["cv2"], y, f"{pfx}_cv2")
            if mod.state.get("add", False):
                out = uid(f"{pfx}_add")
                nodes.append(make_node_proto("Add", [x_in, y], [out]))
                return out
            return y

        def add_c3k(mod, x_in, pfx):
            mods = mod.state["_modules"]
            y1 = add_conv_bn_act(mods["cv1"], x_in, f"{pfx}_cv1")
            y2 = add_conv_bn_act(mods["cv2"], x_in, f"{pfx}_cv2")
            m_mods = mods["m"].state["_modules"]
            for k, bm in m_mods.items():
                y1 = add_bottleneck(bm, y1, f"{pfx}_m{k}")
            cat_out = uid(f"{pfx}_cat")
            nodes.append(make_node_proto("Concat", [y1, y2], [cat_out], attrs=[make_attr_int("axis", 1)]))
            return add_conv_bn_act(mods["cv3"], cat_out, f"{pfx}_cv3")

        def add_c3k2(mod, x_in, pfx):
            mods = mod.state["_modules"]
            c_split = int(mod.state["c"])
            cv1_out = add_conv_bn_act(mods["cv1"], x_in, f"{pfx}_cv1")
            y0 = uid(f"{pfx}_sp0")
            y1 = uid(f"{pfx}_sp1")
            sp_nm = add_const(f"{pfx}_split", np.array([c_split, c_split], dtype=np.int64))
            nodes.append(make_node_proto("Split", [cv1_out, sp_nm], [y0, y1], attrs=[make_attr_int("axis", 1)]))
            chunks = [y0, y1]
            m_mods = mods["m"].state["_modules"]
            cur = y1
            for k, sub_m in m_mods.items():
                sname = getattr(sub_m, "_name", "")
                if sname == "C3k":
                    cur = add_c3k(sub_m, cur, f"{pfx}_m{k}")
                else:
                    cur = add_bottleneck(sub_m, cur, f"{pfx}_m{k}")
                chunks.append(cur)
            cat_out = uid(f"{pfx}_cat")
            nodes.append(make_node_proto("Concat", chunks, [cat_out], attrs=[make_attr_int("axis", 1)]))
            return add_conv_bn_act(mods["cv2"], cat_out, f"{pfx}_cv2")

        def add_sppf(mod, x_in, pfx):
            mods = mod.state["_modules"]
            y0 = add_conv_bn_act(mods["cv1"], x_in, f"{pfx}_cv1")
            pools = [y0]
            cur = y0
            for i in range(3):
                p_out = uid(f"{pfx}_pool{i}")
                attrs = [
                    make_attr_ints("kernel_shape", [5, 5]),
                    make_attr_ints("strides", [1, 1]),
                    make_attr_ints("pads", [2, 2, 2, 2]),
                ]
                nodes.append(make_node_proto("MaxPool", [cur], [p_out], attrs=attrs))
                pools.append(p_out)
                cur = p_out
            cat_out = uid(f"{pfx}_cat")
            nodes.append(make_node_proto("Concat", pools, [cat_out], attrs=[make_attr_int("axis", 1)]))
            return add_conv_bn_act(mods["cv2"], cat_out, f"{pfx}_cv2")

        def add_c2psa(mod, x_in, pfx, feat_h=20, feat_w=20):
            mods = mod.state["_modules"]
            c_split = int(mod.state["c"])
            cv1_out = add_conv_bn_act(mods["cv1"], x_in, f"{pfx}_cv1")
            a = uid(f"{pfx}_a")
            b = uid(f"{pfx}_b")
            sp_nm = add_const(f"{pfx}_split", np.array([c_split, c_split], dtype=np.int64))
            nodes.append(make_node_proto("Split", [cv1_out, sp_nm], [a, b], attrs=[make_attr_int("axis", 1)]))
            m_mods = mods["m"].state["_modules"]
            cur = b
            for k, psa in m_mods.items():
                p_mods = psa.state["_modules"]
                attn = p_mods["attn"]
                a_mods = attn.state["_modules"]
                num_heads = int(attn.state["num_heads"])
                key_dim = int(attn.state["key_dim"])
                head_dim = int(attn.state["head_dim"])
                scale_val = float(attn.state["scale"])
                hw = feat_h * feat_w

                qkv = add_conv_bn_act(a_mods["qkv"], cur, f"{pfx}_psa{k}_qkv")
                # Reshape qkv from [1, 256, H, W] -> [1, num_heads, key_dim*2 + head_dim, H*W]
                sh_qkv = add_const(f"{pfx}_sh_qkv", np.array([1, num_heads, key_dim * 2 + head_dim, hw], dtype=np.int64))
                qkv_4d = uid(f"{pfx}_qkv4d")
                nodes.append(make_node_proto("Reshape", [qkv, sh_qkv], [qkv_4d]))
                q, k_t, v_t = uid(f"{pfx}_q"), uid(f"{pfx}_k"), uid(f"{pfx}_v")
                sp_qkv = add_const(f"{pfx}_sp_qkv", np.array([key_dim, key_dim, head_dim], dtype=np.int64))
                nodes.append(make_node_proto("Split", [qkv_4d, sp_qkv], [q, k_t, v_t], attrs=[make_attr_int("axis", 2)]))

                # q_T: transpose [1, nh, key_dim, hw] -> [1, nh, hw, key_dim]
                q_T = uid(f"{pfx}_qT")
                nodes.append(make_node_proto("Transpose", [q], [q_T], attrs=[make_attr_ints("perm", [0, 1, 3, 2])]))
                qk = uid(f"{pfx}_qk")
                nodes.append(make_node_proto("MatMul", [q_T, k_t], [qk]))
                sc_c = add_const(f"{pfx}_scale", np.array(scale_val, dtype=np.float32))
                qk_sc = uid(f"{pfx}_qk_sc")
                nodes.append(make_node_proto("Mul", [qk, sc_c], [qk_sc]))
                attn_w = uid(f"{pfx}_softmax")
                nodes.append(make_node_proto("Softmax", [qk_sc], [attn_w], attrs=[make_attr_int("axis", -1)]))

                # v_t @ attn_w^T: [1, nh, head_dim, hw] @ [1, nh, hw, hw]
                attn_wT = uid(f"{pfx}_attn_wT")
                nodes.append(make_node_proto("Transpose", [attn_w], [attn_wT], attrs=[make_attr_ints("perm", [0, 1, 3, 2])]))
                av = uid(f"{pfx}_av")
                nodes.append(make_node_proto("MatMul", [v_t, attn_wT], [av]))
                sh_2d = add_const(f"{pfx}_sh2d", np.array([1, c_split, feat_h, feat_w], dtype=np.int64))
                av_2d = uid(f"{pfx}_av2d")
                nodes.append(make_node_proto("Reshape", [av, sh_2d], [av_2d]))

                v_2d = uid(f"{pfx}_v2d")
                nodes.append(make_node_proto("Reshape", [v_t, sh_2d], [v_2d]))
                pe_out = add_conv_bn_act(a_mods["pe"], v_2d, f"{pfx}_pe")
                av_pe = uid(f"{pfx}_av_pe")
                nodes.append(make_node_proto("Add", [av_2d, pe_out], [av_pe]))
                proj_out = add_conv_bn_act(a_mods["proj"], av_pe, f"{pfx}_proj")

                cur1 = uid(f"{pfx}_psa_add1")
                nodes.append(make_node_proto("Add", [cur, proj_out], [cur1]))
                ffn_mods = p_mods["ffn"].state["_modules"]
                f0 = add_conv_bn_act(ffn_mods["0"], cur1, f"{pfx}_ffn0")
                f1 = add_conv_bn_act(ffn_mods["1"], f0, f"{pfx}_ffn1")
                cur2 = uid(f"{pfx}_psa_add2")
                nodes.append(make_node_proto("Add", [cur1, f1], [cur2]))
                cur = cur2
            cat_out = uid(f"{pfx}_cat")
            nodes.append(make_node_proto("Concat", [a, cur], [cat_out], attrs=[make_attr_int("axis", 1)]))
            return add_conv_bn_act(mods["cv2"], cat_out, f"{pfx}_cv2")

        layer_outs = {}
        cur_x = "images"
        for idx_str, mod in seq.items():
            idx = int(idx_str)
            mtype = getattr(mod, "_name", "")
            f_in = mod.state.get("f", -1)
            if idx == 23:
                break
            if isinstance(f_in, int):
                x_in = cur_x if f_in == -1 else layer_outs[f_in]
            else:
                x_in = [cur_x if fi == -1 else layer_outs[fi] for fi in f_in]

            if mtype == "Conv":
                cur_x = add_conv_bn_act(mod, x_in, f"L{idx}")
            elif mtype == "C3k2":
                cur_x = add_c3k2(mod, x_in, f"L{idx}")
            elif mtype == "SPPF":
                cur_x = add_sppf(mod, x_in, f"L{idx}")
            elif mtype == "C2PSA":
                cur_x = add_c2psa(mod, x_in, f"L{idx}", feat_h=20, feat_w=20)
            elif mtype == "Upsample":
                roi_nm = add_const(f"L{idx}_roi", np.array([], dtype=np.float32))
                sc_nm = add_const(f"L{idx}_scales", np.array([1.0, 1.0, 2.0, 2.0], dtype=np.float32))
                up_out = uid(f"L{idx}_up")
                nodes.append(make_node_proto("Resize", [x_in, roi_nm, sc_nm], [up_out], attrs=[make_attr_string("mode", "nearest")]))
                cur_x = up_out
            elif mtype == "Concat":
                cat_out = uid(f"L{idx}_cat")
                nodes.append(make_node_proto("Concat", x_in, [cat_out], attrs=[make_attr_int("axis", 1)]))
                cur_x = cat_out
            else:
                raise ValueError(f"Unknown layer {idx}: {mtype}")
            layer_outs[idx] = cur_x

        det_mod = seq["23"]
        det_mods = det_mod.state["_modules"]
        nc = int(det_mod.state["nc"])
        cv2_branches = det_mods["cv2"].state["_modules"]
        cv3_branches = det_mods["cv3"].state["_modules"]
        feat_idxs = [16, 19, 22]
        hw_sizes = [(80, 80), (40, 40), (20, 20)]

        box_outs = []
        cls_outs = []
        cls_feat_outs = []
        box_feat_outs = []
        for s_i, f_idx in enumerate(feat_idxs):
            fin = layer_outs[f_idx]
            # Box branch: cv2.s_i.0 -> cv2.s_i.1 -> cv2.s_i.2
            b_mods = cv2_branches[str(s_i)].state["_modules"]
            bx = add_conv_bn_act(b_mods["0"], fin, f"D_b{s_i}_0")
            bx_feat = add_conv_bn_act(b_mods["1"], bx, f"D_b{s_i}_1")
            box_feat_outs.append((bx_feat, hw_sizes[s_i]))
            bx = add_plain_conv(b_mods["2"], bx_feat, f"D_b{s_i}_2")
            sh_b = add_const(f"D_b{s_i}_sh", np.array([1, 64, -1], dtype=np.int64))
            bx_flat = uid(f"D_b{s_i}_flat")
            nodes.append(make_node_proto("Reshape", [bx, sh_b], [bx_flat]))
            box_outs.append(bx_flat)

            # Cls branch: cv3.s_i.0 (Sequential of 2 Conv) -> cv3.s_i.1 (Sequential of 2 Conv) -> cv3.s_i.2 (Conv2d)
            c_mods = cv3_branches[str(s_i)].state["_modules"]
            c0_mods = c_mods["0"].state["_modules"]
            cx = add_conv_bn_act(c0_mods["0"], fin, f"D_c{s_i}_0_0")
            cx = add_conv_bn_act(c0_mods["1"], cx, f"D_c{s_i}_0_1")
            c1_mods = c_mods["1"].state["_modules"]
            cx = add_conv_bn_act(c1_mods["0"], cx, f"D_c{s_i}_1_0")
            cx = add_conv_bn_act(c1_mods["1"], cx, f"D_c{s_i}_1_1")
            cls_feat_outs.append((cx, hw_sizes[s_i]))
            cx_logits = add_plain_conv(c_mods["2"], cx, f"D_c{s_i}_2")
            cx_prob = uid(f"D_c{s_i}_prob")
            nodes.append(make_node_proto("Sigmoid", [cx_logits], [cx_prob]))
            sh_c = add_const(f"D_c{s_i}_sh", np.array([1, nc, -1], dtype=np.int64))
            cx_flat = uid(f"D_c{s_i}_flat")
            nodes.append(make_node_proto("Reshape", [cx_prob, sh_c], [cx_flat]))
            cls_outs.append(cx_flat)

        nodes.append(make_node_proto("Concat", box_outs, ["raw_boxes"], attrs=[make_attr_int("axis", 2)]))
        nodes.append(make_node_proto("Concat", cls_outs, ["cls_probs"], attrs=[make_attr_int("axis", 2)]))

        inputs_vi = [make_value_info_proto("images", 1, [1, 3, 640, 640])]
        outputs_vi = [
            make_value_info_proto("raw_boxes", 1, [1, 64, 8400]),
            make_value_info_proto("cls_probs", 1, [1, nc, 8400]),
        ]
        if include_neck_outputs:
            for s_i, (bf_name, (fh, fw)) in enumerate(box_feat_outs):
                out_nm = f"box_feat_{s_i}"
                nodes.append(make_node_proto("Identity", [bf_name], [out_nm]))
                outputs_vi.append(make_value_info_proto(out_nm, 1, [1, 64, fh, fw]))
            for s_i, (cf_name, (fh, fw)) in enumerate(cls_feat_outs):
                out_nm = f"cls_feat_{s_i}"
                nodes.append(make_node_proto("Identity", [cf_name], [out_nm]))
                outputs_vi.append(make_value_info_proto(out_nm, 1, [1, 64, fh, fw]))
            for s_i, f_idx in enumerate(feat_idxs):
                out_nm = f"neck_feat_{s_i}"
                ch_n = [64, 128, 256][s_i]
                fh, fw = hw_sizes[s_i]
                nodes.append(make_node_proto("Identity", [layer_outs[f_idx]], [out_nm]))
                outputs_vi.append(make_value_info_proto(out_nm, 1, [1, ch_n, fh, fw]))

        model_bytes = make_model_proto(nodes, inits, inputs_vi, outputs_vi, opset=13)
        with open(onnx_path, "wb") as f:
            f.write(model_bytes)
        return nc

if __name__ == "__main__":
    nc = convert_yolo_pt_to_onnx("weights/car-baseline-85cc33d3868c.pt", "/tmp/car_yolo26n.onnx", include_neck_outputs=True)
    print("Exported /tmp/car_yolo26n.onnx with nc =", nc)
    sess = ort.InferenceSession("/tmp/car_yolo26n.onnx", providers=["CPUExecutionProvider"])
    print("Successfully loaded /tmp/car_yolo26n.onnx in ONNXRuntime!")
