#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script đóng gói, huấn luyện & xuất file mô hình Bãi đỗ xe 3 lớp
({0: corner, 1: horizontal_line, 2: vertical_line}) cho D-SMART-PARK-WEB.

Tính năng:
1. Tự động quét tìm file trọng số ô đỗ 3 lớp (best.pt) đã train trên máy
   hoặc huấn luyện mới từ datasets/fpv_parking/parking_fpv_dataset.yaml (--force-train).
2. Sao chép trọng số chuẩn vào weights/parking_slot_yolo26n_best.pt và
   cập nhật dual_config.json -> slot_mode='yolo'.
3. Tự động đóng gói & xuất file gói model độc lập:
   - parking_slot_yolo26n_trained_export.zip (chứa .pt, metadata SHA256, dataset yaml, dual_config.json)
   - Tuỳ chọn xuất sang ONNX (--export-onnx) để triển khai đa nền tảng.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
import sys

_this_dir = Path(__file__).resolve().parent
for _cand in [_this_dir, _this_dir.parent, _this_dir.parent / "3_CODE_THUAT_TOAN", _this_dir.parent / "2_MODELS", _this_dir.parent / "5_DATASETS"]:
    if _cand.exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from vehicle_detector import CAR_SHA256, file_sha256, model_names

ROOT = _this_dir.parent if (_this_dir.parent / "2_MODELS").exists() or (_this_dir.parent / "3_CODE_THUAT_TOAN").exists() else _this_dir


def resolve_dataset_root() -> Path:
    for cand in (ROOT / "5_DATASETS" / "datasets" / "fpv_parking", ROOT / "datasets" / "fpv_parking"):
        if cand.exists():
            return cand
    return ROOT / "5_DATASETS" / "datasets" / "fpv_parking"


def resolve_weights_dir() -> Path:
    for cand in (ROOT / "2_MODELS" / "weights", ROOT / "weights"):
        if cand.exists():
            return cand
    return ROOT / "2_MODELS" / "weights"


def resolve_dual_config_path() -> Path:
    for cand in (ROOT / "2_MODELS" / "dual_config.json", ROOT / "dual_config.json"):
        if cand.exists():
            return cand
    return ROOT / "2_MODELS" / "dual_config.json"

CLEAN_POS_LABELS = {'train/test_1_f00035.txt': '0 0.473249 0.335332 0.038000 0.050000\n0 0.526562 0.331395 0.038000 0.050000\n0 0.516135 0.558534 0.038000 0.050000\n0 0.465783 0.551593 0.038000 0.050000\n1 0.499905 0.333363 0.065313 0.040000\n2 0.521348 0.444964 0.038000 0.239139\n1 0.490959 0.555063 0.062352 0.040000\n2 0.469516 0.443462 0.038000 0.228261\n0 0.579608 0.305624 0.038000 0.050000\n0 0.572922 0.492308 0.038000 0.050000\n0 0.523487 0.492275 0.038000 0.050000\n1 0.554757 0.309322 0.061702 0.040000\n2 0.576265 0.398966 0.038000 0.198684\n1 0.548204 0.492291 0.061436 0.040000\n2 0.526696 0.402648 0.038000 0.191254\n0 0.622677 0.287299 0.038000 0.050000\n0 0.620428 0.480175 0.038000 0.050000\n1 0.601421 0.288700 0.054513 0.040000\n2 0.621553 0.383737 0.038000 0.204875\n1 0.597068 0.475265 0.058719 0.040000', 'train/test_1_f00070.txt': '0 0.469872 0.199498 0.038000 0.050000\n0 0.529634 0.207912 0.038000 0.050000\n0 0.516374 0.413774 0.038000 0.050000\n0 0.459650 0.400216 0.038000 0.050000\n1 0.499753 0.203705 0.071762 0.040000\n2 0.523004 0.310843 0.038000 0.217863\n1 0.488012 0.406995 0.068724 0.040000\n2 0.464761 0.299857 0.038000 0.212718\n0 0.532725 0.159918 0.038000 0.050000\n0 0.589632 0.162357 0.038000 0.050000\n0 0.579742 0.384365 0.038000 0.050000\n0 0.519177 0.370266 0.038000 0.050000\n1 0.561179 0.161137 0.068906 0.040000\n2 0.584687 0.273361 0.038000 0.234009\n1 0.549459 0.377316 0.072566 0.040100\n2 0.525951 0.265092 0.038000 0.222348\n0 0.590948 0.132801 0.038000 0.050000\n0 0.642446 0.131692 0.038000 0.050000\n0 0.632728 0.349852 0.038000 0.050000\n0 0.581600 0.342654 0.038000 0.050000\n1 0.616697 0.132246 0.063498 0.040000\n2 0.637587 0.240772 0.038000 0.230160\n1 0.607164 0.346253 0.063128 0.040000\n2 0.586274 0.237728 0.038000 0.221853', 'train/test_1_f00280.txt': '0 0.399254 0.440636 0.038000 0.050000\n0 0.472004 0.326971 0.038000 0.050000\n0 0.612082 0.652022 0.038000 0.050000\n0 0.539031 0.765853 0.038000 0.050000\n1 0.435629 0.383803 0.084750 0.139665\n2 0.542043 0.489496 0.162078 0.337051\n1 0.575556 0.708938 0.085052 0.139831\n2 0.469142 0.603245 0.161777 0.337218', 'train/test_1_f00595.txt': '0 0.733202 0.699078 0.038000 0.050000\n0 0.736380 0.792604 0.038000 0.050000\n0 0.633643 0.808794 0.038000 0.050000\n0 0.627841 0.718145 0.038000 0.050000\n2 0.734791 0.745841 0.038000 0.105526\n1 0.685012 0.800699 0.114737 0.042189\n2 0.630742 0.763469 0.038000 0.102649\n1 0.680521 0.708611 0.117361 0.045067\n0 0.760670 0.805523 0.038000 0.050000\n0 0.764891 0.893399 0.038000 0.050000\n0 0.653755 0.915883 0.038000 0.050000\n0 0.646762 0.828567 0.038000 0.050000\n2 0.762780 0.849461 0.038000 0.099876\n1 0.709323 0.904641 0.123136 0.048484\n2 0.650258 0.872225 0.038000 0.099315\n1 0.703716 0.817045 0.125908 0.049045', 'train/test_1_f00665.txt': '0 0.909535 0.177792 0.038000 0.050000\n0 0.969682 0.176400 0.038000 0.050000\n0 0.970622 0.404202 0.038000 0.050000\n0 0.912713 0.405542 0.038000 0.050000\n1 0.939608 0.177096 0.072147 0.040000\n2 0.970152 0.290301 0.038000 0.239801\n1 0.941668 0.404872 0.069909 0.040000\n2 0.911124 0.291667 0.038000 0.239749', 'train/test_1_f00735.txt': '0 0.597275 0.187897 0.038000 0.050000\n0 0.668485 0.155716 0.038000 0.050000\n0 0.726955 0.492243 0.038000 0.050000\n0 0.650316 0.527097 0.038000 0.050000\n1 0.632880 0.171806 0.083210 0.058181\n2 0.697720 0.323979 0.080470 0.348527\n1 0.688636 0.509670 0.088639 0.060855\n2 0.623795 0.357497 0.075041 0.351200\n0 0.655836 0.082914 0.038000 0.050000\n0 0.739424 0.041756 0.038000 0.050000\n0 0.791099 0.378816 0.038000 0.050000\n0 0.715240 0.424816 0.038000 0.050000\n1 0.697630 0.062335 0.095588 0.067158\n2 0.765262 0.210286 0.073675 0.349060\n1 0.753170 0.401816 0.087859 0.072000\n2 0.685538 0.253865 0.081404 0.353901', 'train/test_1_f01295.txt': '0 0.885499 0.326938 0.038000 0.050000\n0 0.942220 0.333337 0.038000 0.050000\n0 0.931164 0.583059 0.038000 0.050000\n0 0.871195 0.584644 0.038000 0.050000\n1 0.913859 0.330138 0.068722 0.040000\n2 0.936692 0.458198 0.038000 0.261722\n1 0.901180 0.583852 0.071970 0.040000\n2 0.878347 0.455791 0.038000 0.269706', 'train/test_1_f01330.txt': '0 0.781781 0.264916 0.038000 0.050000\n0 0.836839 0.288964 0.038000 0.050000\n0 0.803250 0.564574 0.038000 0.050000\n0 0.743333 0.541495 0.038000 0.050000\n1 0.809310 0.276940 0.067057 0.050049\n2 0.820044 0.426769 0.055589 0.287609\n1 0.773291 0.553034 0.071917 0.049078\n2 0.762557 0.403205 0.060448 0.288580\n0 0.930154 0.328300 0.038000 0.050000\n0 0.897883 0.589345 0.038000 0.050000\n1 0.883629 0.307538 0.105048 0.067524\n2 0.914018 0.458823 0.054270 0.273045\n1 0.851246 0.571382 0.105274 0.061926', 'train/test_1_f01400.txt': '0 0.534741 0.225064 0.038000 0.050000\n0 0.654200 0.278079 0.038000 0.050000\n0 0.617785 0.611588 0.038000 0.050000\n0 0.490887 0.567796 0.038000 0.050000\n1 0.594471 0.251572 0.131459 0.079014\n2 0.635992 0.444833 0.058415 0.345509\n1 0.554336 0.589692 0.138898 0.069791\n2 0.512814 0.396430 0.065854 0.354732\n0 0.662756 0.199719 0.038000 0.050000\n0 0.766825 0.223843 0.038000 0.050000\n0 0.713195 0.681421 0.038000 0.050000\n0 0.612661 0.658517 0.038000 0.050000\n1 0.714791 0.211781 0.116069 0.050123\n2 0.740010 0.452632 0.075630 0.469578\n1 0.662928 0.669969 0.112534 0.048903\n0 0.853488 0.253936 0.038000 0.050000\n0 0.818777 0.623982 0.038000 0.050000\n0 0.722441 0.602528 0.038000 0.050000\n1 0.810146 0.238979 0.098684 0.055914\n2 0.836132 0.438959 0.056710 0.382046\n1 0.770609 0.613255 0.108336 0.047454\n2 0.744623 0.413275 0.066363 0.390505', 'train/test_1_f01435.txt': '0 0.457829 0.061946 0.038000 0.050000\n0 0.560665 0.158872 0.038000 0.050000\n0 0.439649 0.582383 0.038000 0.050000\n0 0.344745 0.517981 0.038000 0.050000\n1 0.509247 0.110409 0.114836 0.122926\n2 0.500157 0.370628 0.143016 0.435511\n1 0.392197 0.550182 0.106905 0.090402\n2 0.401287 0.289963 0.135084 0.468035\n0 0.669876 0.244136 0.038000 0.050000\n0 0.558161 0.656231 0.038000 0.050000\n0 0.447051 0.556481 0.038000 0.050000\n1 0.615270 0.201504 0.121210 0.111263\n2 0.614018 0.450183 0.133715 0.424096\n1 0.502606 0.606356 0.123110 0.125750\n0 0.691018 0.166145 0.038000 0.050000\n0 0.786595 0.261118 0.038000 0.050000\n0 0.684889 0.671266 0.038000 0.050000\n0 0.578796 0.580111 0.038000 0.050000\n1 0.738806 0.213632 0.107576 0.120974\n2 0.735742 0.466192 0.123705 0.422147\n1 0.631843 0.625688 0.118093 0.117155\n2 0.634907 0.373128 0.134222 0.425966', 'train/test_1_f01470.txt': '0 0.675765 0.350250 0.038000 0.050000\n0 0.713851 0.456983 0.038000 0.050000\n0 0.564802 0.612349 0.038000 0.050000\n0 0.529548 0.518737 0.038000 0.050000\n2 0.694808 0.403616 0.060085 0.118733\n1 0.639326 0.534666 0.161049 0.181366\n2 0.547175 0.565543 0.057254 0.105612\n1 0.602657 0.434493 0.158217 0.194487', 'train/test_1_f01505.txt': '0 0.902241 0.629286 0.038000 0.050000\n0 0.941091 0.706503 0.038000 0.050000\n0 0.867650 0.823049 0.038000 0.050000\n0 0.825189 0.739348 0.038000 0.050000\n2 0.921666 0.667895 0.060849 0.089216\n1 0.904371 0.764776 0.085441 0.142546\n2 0.846420 0.781198 0.064461 0.095701\n1 0.863715 0.684317 0.089052 0.136062\n0 0.981000 0.794868 0.038000 0.050000\n0 0.884045 0.957577 0.038000 0.050000\n0 0.840548 0.872374 0.038000 0.050000\n2 0.963195 0.751616 0.066231 0.098504\n1 0.934678 0.876222 0.113265 0.188709\n2 0.862297 0.914976 0.065497 0.097203\n1 0.890814 0.790369 0.112531 0.190011', 'train/test_1_f01575.txt': '0 0.418605 0.278730 0.038000 0.050000\n0 0.491233 0.148334 0.038000 0.050000\n0 0.639104 0.411643 0.038000 0.050000\n0 0.569850 0.551833 0.038000 0.050000\n2 0.454919 0.213532 0.094628 0.142395\n2 0.565169 0.279989 0.169871 0.275309\n2 0.604477 0.481738 0.091254 0.152190\n2 0.494227 0.415281 0.173245 0.285103', 'train/test_1_f01645.txt': '0 0.220114 0.034984 0.038000 0.050000\n0 0.314179 0.028980 0.038000 0.050000\n0 0.319073 0.368135 0.038000 0.050000\n0 0.220289 0.379999 0.038000 0.050000\n1 0.267147 0.031982 0.106065 0.040000\n2 0.316626 0.198558 0.038000 0.351154\n1 0.269681 0.374067 0.110784 0.040000\n2 0.220202 0.207491 0.038000 0.357015', 'train/test_2_f00035.txt': '0 0.377915 0.147375 0.038000 0.050000\n0 0.383300 0.026287 0.038000 0.050000\n0 0.550139 0.044617 0.038000 0.050000\n0 0.549509 0.163827 0.038000 0.050000\n2 0.380608 0.086831 0.038000 0.133088\n1 0.466720 0.035452 0.178839 0.044330\n2 0.549824 0.104222 0.038000 0.131210\n1 0.463712 0.155601 0.183593 0.042452', 'train/test_2_f00070.txt': '0 0.660220 0.108011 0.038000 0.050000\n0 0.702164 0.056673 0.038000 0.050000\n0 0.769295 0.199770 0.038000 0.050000\n0 0.727564 0.262224 0.038000 0.050000\n1 0.681192 0.082342 0.053944 0.077338\n2 0.735730 0.128221 0.089131 0.155098\n1 0.748430 0.230997 0.053731 0.088453\n2 0.693892 0.185117 0.089344 0.166213\n0 0.575188 0.093471 0.038000 0.050000\n0 0.622948 0.025000 0.038000 0.050000\n0 0.677229 0.310983 0.038000 0.050000\n1 0.599068 0.058065 0.059759 0.096812\n2 0.671827 0.134589 0.119759 0.235861\n1 0.698968 0.278751 0.055477 0.090462\n2 0.626209 0.202227 0.124041 0.229512\n0 0.343169 0.529380 0.038000 0.050000\n0 0.442826 0.465896 0.038000 0.050000\n0 0.505948 0.802971 0.038000 0.050000\n0 0.409838 0.864196 0.038000 0.050000\n1 0.392998 0.497638 0.111657 0.089484\n2 0.474387 0.634433 0.085122 0.349075\n1 0.457893 0.833583 0.108110 0.087225\n2 0.376504 0.696788 0.088669 0.346816\n0 0.278395 0.716980 0.038000 0.050000\n0 0.369028 0.659244 0.038000 0.050000\n0 0.422257 0.926563 0.038000 0.050000\n0 0.332818 0.975000 0.038000 0.050000\n1 0.323711 0.688112 0.102634 0.083736\n2 0.395643 0.792903 0.075229 0.279319\n1 0.377538 0.955050 0.101439 0.082975\n2 0.305606 0.850259 0.076424 0.278558', 'train/test_2_f00105.txt': '0 0.337335 0.547257 0.038000 0.050000\n0 0.440750 0.532515 0.038000 0.050000\n0 0.446363 0.907719 0.038000 0.050000\n0 0.347406 0.913846 0.038000 0.050000\n1 0.389042 0.539886 0.115415 0.040742\n2 0.443556 0.720117 0.038000 0.387204\n1 0.396885 0.910783 0.110957 0.040000\n2 0.342370 0.730552 0.038000 0.378590\n0 0.439680 0.435902 0.038000 0.050000\n0 0.546799 0.439207 0.038000 0.050000\n0 0.547402 0.905283 0.038000 0.050000\n1 0.493240 0.437554 0.119120 0.040000\n2 0.547101 0.672245 0.038000 0.478076\n1 0.496565 0.907378 0.113674 0.040000\n2 0.442704 0.672687 0.038000 0.485570\n0 0.706610 0.133971 0.038000 0.050000\n0 0.760759 0.089798 0.038000 0.050000\n0 0.816490 0.367462 0.038000 0.050000\n0 0.766580 0.402668 0.038000 0.050000\n1 0.733685 0.111884 0.066149 0.070172\n2 0.788625 0.228630 0.077730 0.289664\n1 0.791535 0.385065 0.061910 0.061205\n2 0.736595 0.268319 0.081969 0.280697', 'train/test_2_f00140.txt': '0 0.338394 0.492385 0.038000 0.050000\n0 0.420778 0.494216 0.038000 0.050000\n0 0.405296 0.778785 0.038000 0.050000\n0 0.333502 0.773178 0.038000 0.050000\n1 0.379586 0.493301 0.094384 0.040000\n2 0.413037 0.636501 0.038000 0.296569\n1 0.369399 0.775982 0.083794 0.040000\n2 0.335948 0.632781 0.038000 0.292792\n0 0.424828 0.419761 0.038000 0.050000\n0 0.516026 0.435011 0.038000 0.050000\n0 0.502087 0.730023 0.038000 0.050000\n0 0.408388 0.721946 0.038000 0.050000\n1 0.470427 0.427386 0.103197 0.041250\n2 0.509056 0.582517 0.038000 0.307012\n1 0.455238 0.725985 0.105699 0.040000\n2 0.416608 0.570853 0.038440 0.314186\n0 0.518768 0.376961 0.038000 0.050000\n0 0.605313 0.386717 0.038000 0.050000\n0 0.586684 0.722509 0.038000 0.050000\n1 0.562041 0.381839 0.098545 0.040000\n2 0.595998 0.554613 0.040629 0.347792\n1 0.544786 0.717786 0.095796 0.040000\n2 0.510828 0.545012 0.038000 0.348102', 'train/test_2_f00210.txt': '0 0.440974 0.298000 0.038000 0.050000\n0 0.514952 0.316699 0.038000 0.050000\n0 0.505407 0.515413 0.038000 0.050000\n0 0.429710 0.503922 0.038000 0.050000\n1 0.477963 0.307350 0.085978 0.044698\n2 0.510180 0.416056 0.038000 0.210715\n1 0.467559 0.509667 0.087697 0.040000\n2 0.435342 0.400961 0.038000 0.217921\n0 0.516679 0.280742 0.038000 0.050000\n0 0.585420 0.288688 0.038000 0.050000\n0 0.570286 0.511502 0.038000 0.050000\n1 0.551050 0.284715 0.080741 0.040000\n2 0.577853 0.400095 0.038000 0.234814\n1 0.538175 0.506627 0.076222 0.040000\n2 0.511371 0.391247 0.038000 0.233010\n0 0.587561 0.257174 0.038000 0.050000\n0 0.651270 0.266846 0.038000 0.050000\n0 0.637092 0.502567 0.038000 0.050000\n1 0.619416 0.262010 0.075710 0.040000\n2 0.644181 0.384707 0.038000 0.247721\n1 0.604163 0.500057 0.077859 0.040000\n2 0.579397 0.377361 0.038327 0.252373', 'train/test_2_f00245.txt': '0 0.487743 0.266594 0.038000 0.050000\n0 0.555343 0.276881 0.038000 0.050000\n0 0.551906 0.483908 0.038000 0.050000\n0 0.480583 0.483388 0.038000 0.050000\n1 0.521543 0.271738 0.079600 0.040000\n2 0.553624 0.380394 0.038000 0.219027\n1 0.516245 0.483648 0.083323 0.040000\n2 0.484163 0.374991 0.038000 0.228794\n0 0.555736 0.253175 0.038000 0.050000\n0 0.617410 0.258250 0.038000 0.050000\n0 0.618219 0.490814 0.038000 0.050000\n1 0.586573 0.255712 0.073674 0.040000\n2 0.617814 0.374532 0.038000 0.244563\n1 0.584987 0.491896 0.078463 0.040000\n0 0.672683 0.240336 0.038000 0.050000\n0 0.666256 0.449338 0.038000 0.050000\n0 0.618085 0.452274 0.038000 0.050000\n1 0.645011 0.239172 0.067343 0.040000\n2 0.669470 0.344837 0.038000 0.221003\n1 0.642170 0.450806 0.060172 0.040000\n2 0.617712 0.345141 0.038000 0.226266', 'train/test_2_f00280.txt': '0 0.575782 0.220745 0.038000 0.050000\n0 0.634401 0.235725 0.038000 0.050000\n0 0.624228 0.418707 0.038000 0.050000\n0 0.568600 0.412415 0.038000 0.050000\n1 0.605092 0.228235 0.070619 0.040980\n2 0.629314 0.327216 0.038000 0.194982\n1 0.596414 0.415561 0.067628 0.040000\n2 0.572191 0.316580 0.038000 0.203670\n0 0.632899 0.199486 0.038000 0.050000\n0 0.685225 0.209580 0.038000 0.050000\n0 0.676575 0.408415 0.038000 0.050000\n1 0.659062 0.204533 0.064326 0.040000\n2 0.680900 0.308997 0.038000 0.210835\n1 0.650059 0.407503 0.065032 0.040000\n2 0.628221 0.303039 0.038000 0.219105\n0 0.690015 0.178228 0.038000 0.050000\n0 0.736049 0.183434 0.038000 0.050000\n0 0.728922 0.398123 0.038000 0.050000\n1 0.713032 0.180831 0.058034 0.040000\n2 0.732486 0.290778 0.038000 0.226688\n1 0.703705 0.399445 0.062436 0.040000', 'train/test_2_f00315.txt': '0 0.661256 0.170792 0.038000 0.050000\n0 0.714786 0.172685 0.038000 0.050000\n0 0.712771 0.352775 0.038000 0.050000\n0 0.661205 0.350952 0.038000 0.050000\n1 0.688021 0.171738 0.065529 0.040000\n2 0.713778 0.262730 0.038000 0.192091\n1 0.686988 0.351864 0.063566 0.040000\n2 0.661231 0.260872 0.038000 0.192160\n0 0.761595 0.157708 0.038000 0.050000\n0 0.758293 0.334799 0.038000 0.050000\n1 0.738311 0.154404 0.058568 0.040000\n2 0.759944 0.246253 0.038000 0.189091\n1 0.735642 0.333998 0.057303 0.040000', 'train/test_2_f00595.txt': '0 0.324111 0.193694 0.038000 0.050000\n0 0.379643 0.091525 0.038000 0.050000\n0 0.488213 0.256123 0.038000 0.050000\n0 0.435883 0.374929 0.038000 0.050000\n2 0.351877 0.142609 0.077532 0.114169\n1 0.433928 0.173824 0.120570 0.190598\n2 0.462048 0.315526 0.074329 0.130806\n1 0.379997 0.284311 0.123772 0.207235', 'train/test_2_f01155.txt': '0 0.188824 0.157009 0.038000 0.050000\n0 0.241229 0.180527 0.038000 0.050000\n0 0.194186 0.405529 0.038000 0.050000\n0 0.146118 0.372926 0.038000 0.050000\n1 0.215026 0.168768 0.064405 0.049518\n2 0.217707 0.293028 0.069043 0.237002\n1 0.170152 0.389227 0.060068 0.058603\n2 0.167471 0.264968 0.064706 0.227917', 'train/test_2_f01190.txt': '0 0.255237 0.148190 0.038000 0.050000\n0 0.315511 0.171336 0.038000 0.050000\n0 0.267136 0.407481 0.038000 0.050000\n0 0.210635 0.374831 0.038000 0.050000\n1 0.285374 0.159763 0.072274 0.049146\n2 0.291323 0.289408 0.070375 0.248145\n1 0.238885 0.391156 0.068501 0.058649\n2 0.232936 0.261511 0.066603 0.238641', 'train/test_2_f01260.txt': '0 0.298870 0.511885 0.038000 0.050000\n0 0.323967 0.442399 0.038000 0.050000\n0 0.434041 0.568051 0.038000 0.050000\n0 0.407182 0.633235 0.038000 0.050000\n2 0.311418 0.477142 0.047097 0.081486\n1 0.379004 0.505225 0.122074 0.151652\n2 0.420612 0.600643 0.048859 0.080000\n1 0.353026 0.572560 0.120312 0.147350\n0 0.240620 0.613910 0.038000 0.050000\n0 0.283635 0.494816 0.038000 0.050000\n0 0.443308 0.673710 0.038000 0.050000\n0 0.400946 0.790995 0.038000 0.050000\n2 0.262127 0.554363 0.065015 0.131094\n2 0.422127 0.732352 0.064362 0.129286\n1 0.320783 0.702453 0.172326 0.203085\n0 0.254621 0.779820 0.038000 0.050000\n0 0.292278 0.670969 0.038000 0.050000\n0 0.431220 0.824434 0.038000 0.050000\n0 0.393964 0.927585 0.038000 0.050000\n2 0.273450 0.725394 0.059658 0.120852\n1 0.361749 0.747701 0.150942 0.179465\n2 0.412592 0.876010 0.059257 0.115151\n1 0.324292 0.853703 0.151343 0.173765', 'train/test_2_f01295.txt': '0 0.276373 0.516735 0.038000 0.050000\n0 0.295645 0.385396 0.038000 0.050000\n0 0.435424 0.450220 0.038000 0.050000\n0 0.416282 0.590497 0.038000 0.050000\n2 0.286009 0.451066 0.041272 0.143339\n1 0.365534 0.417808 0.151779 0.090823\n2 0.425853 0.520358 0.041142 0.152277\n1 0.346327 0.553616 0.151909 0.099761\n0 0.266761 0.675873 0.038000 0.050000\n0 0.289126 0.523459 0.038000 0.050000\n0 0.470540 0.619102 0.038000 0.050000\n0 0.452492 0.771575 0.038000 0.050000\n2 0.277944 0.599666 0.044365 0.164414\n1 0.379833 0.571280 0.193414 0.121643\n2 0.461516 0.695339 0.040048 0.164473\n1 0.359627 0.723724 0.197731 0.121703\n0 0.300744 0.841101 0.038000 0.050000\n0 0.323577 0.705148 0.038000 0.050000\n0 0.492685 0.792286 0.038000 0.050000\n0 0.469482 0.920936 0.038000 0.050000\n2 0.312161 0.773125 0.044833 0.147953\n1 0.408131 0.748717 0.181108 0.113137\n2 0.481084 0.856611 0.045203 0.140650\n1 0.385113 0.881018 0.180738 0.105835', 'train/test_2_f01330.txt': '0 0.254087 0.396350 0.038000 0.050000\n0 0.268686 0.248402 0.038000 0.050000\n0 0.451772 0.324327 0.038000 0.050000\n0 0.427893 0.469632 0.038000 0.050000\n2 0.261387 0.322376 0.038000 0.159948\n1 0.360229 0.286364 0.195086 0.101926\n2 0.439832 0.396979 0.045879 0.157304\n1 0.340990 0.432991 0.185806 0.099282\n0 0.250366 0.561338 0.038000 0.050000\n0 0.271075 0.403513 0.038000 0.050000\n0 0.454666 0.480920 0.038000 0.050000\n0 0.439805 0.630862 0.038000 0.050000\n2 0.260721 0.482425 0.042709 0.169826\n1 0.362870 0.442216 0.195591 0.103407\n2 0.447235 0.555891 0.038000 0.161942\n1 0.345085 0.596100 0.201439 0.095523\n0 0.291870 0.726446 0.038000 0.050000\n0 0.310632 0.583456 0.038000 0.050000\n0 0.481394 0.646125 0.038000 0.050000\n0 0.460096 0.796209 0.038000 0.050000\n2 0.301251 0.654951 0.040762 0.154990\n1 0.396013 0.614790 0.182762 0.088669\n2 0.470745 0.721167 0.043298 0.162085\n1 0.375983 0.761328 0.180226 0.095764', 'val/test_1_f00000.txt': '0 0.649569 0.411081 0.038000 0.050000\n0 0.698640 0.403938 0.038000 0.050000\n0 0.696167 0.594250 0.038000 0.050000\n0 0.646340 0.593948 0.038000 0.050000\n1 0.674105 0.407510 0.061070 0.040000\n2 0.697403 0.499094 0.038000 0.202312\n1 0.671254 0.594099 0.061827 0.040000\n2 0.647955 0.502514 0.038000 0.194867\n0 0.698170 0.372831 0.038000 0.050000\n0 0.746109 0.368162 0.038000 0.050000\n0 0.746657 0.563757 0.038000 0.050000\n0 0.696370 0.560971 0.038000 0.050000\n1 0.722140 0.370497 0.059939 0.040000\n2 0.746383 0.465959 0.038000 0.207595\n1 0.721513 0.562364 0.062287 0.040000\n2 0.697270 0.466901 0.038000 0.200140\n0 0.746771 0.334581 0.038000 0.050000\n0 0.793579 0.332385 0.038000 0.050000\n0 0.797147 0.533263 0.038000 0.050000\n0 0.746400 0.527994 0.038000 0.050000\n1 0.770175 0.333483 0.058808 0.040000\n2 0.795363 0.432824 0.038000 0.212877\n1 0.771773 0.530629 0.062748 0.040000\n2 0.746585 0.431288 0.038000 0.205413', 'val/test_1_f00210.txt': '0 0.087767 0.160312 0.038000 0.050000\n0 0.175577 0.158386 0.038000 0.050000\n0 0.182160 0.412619 0.038000 0.050000\n0 0.092425 0.417426 0.038000 0.050000\n1 0.131672 0.159349 0.099810 0.040000\n2 0.178869 0.285502 0.038000 0.266232\n1 0.137293 0.415023 0.101735 0.040000\n2 0.090096 0.288869 0.038000 0.269115', 'val/test_1_f01365.txt': '0 0.669589 0.268825 0.038000 0.050000\n0 0.765717 0.314229 0.038000 0.050000\n0 0.721213 0.669911 0.038000 0.050000\n0 0.633055 0.639089 0.038000 0.050000\n1 0.717653 0.291527 0.108128 0.071403\n2 0.743465 0.492070 0.066504 0.367682\n1 0.677134 0.654500 0.100158 0.056821\n2 0.651322 0.453957 0.058534 0.382264\n0 0.767833 0.273430 0.038000 0.050000\n0 0.850339 0.296023 0.038000 0.050000\n0 0.820328 0.648136 0.038000 0.050000\n0 0.743920 0.640208 0.038000 0.050000\n1 0.809086 0.284726 0.094506 0.048593\n2 0.835334 0.472079 0.052011 0.364113\n1 0.782124 0.644172 0.088408 0.040000\n2 0.755877 0.456819 0.045913 0.378778\n0 0.853003 0.264770 0.038000 0.050000\n0 0.919493 0.286859 0.038000 0.050000\n0 0.899923 0.562524 0.038000 0.050000\n0 0.828170 0.556128 0.038000 0.050000\n1 0.886248 0.275815 0.078490 0.048090\n2 0.909708 0.424692 0.041570 0.287665\n1 0.864047 0.559326 0.083753 0.040000\n2 0.840586 0.410449 0.046833 0.303359', 'val/test_1_f01540.txt': '0 0.427269 0.249296 0.038000 0.050000\n0 0.434430 0.087361 0.038000 0.050000\n0 0.609251 0.103504 0.038000 0.050000\n0 0.605108 0.268716 0.038000 0.050000\n2 0.430850 0.168328 0.038000 0.173935\n1 0.521840 0.095432 0.186821 0.042143\n2 0.607179 0.186110 0.038000 0.177212\n1 0.516189 0.259006 0.189839 0.045421', 'val/test_2_f00000.txt': '0 0.114217 0.258274 0.038000 0.050000\n0 0.124341 0.090513 0.038000 0.050000\n0 0.269239 0.105360 0.038000 0.050000\n0 0.265794 0.268572 0.038000 0.050000\n2 0.119279 0.174393 0.038000 0.179761\n1 0.196790 0.097936 0.156897 0.040847\n2 0.267516 0.186966 0.038000 0.175213\n1 0.190005 0.263423 0.163576 0.040000', 'val/test_2_f00175.txt': '0 0.405718 0.374909 0.038000 0.050000\n0 0.469785 0.382852 0.038000 0.050000\n0 0.461228 0.688992 0.038000 0.050000\n0 0.393794 0.680563 0.038000 0.050000\n1 0.437752 0.378880 0.076068 0.040000\n2 0.465507 0.535922 0.038000 0.318140\n1 0.427511 0.684778 0.079434 0.040000\n2 0.399756 0.527736 0.038000 0.317654\n0 0.484786 0.382835 0.038000 0.050000\n0 0.553405 0.391412 0.038000 0.050000\n0 0.542443 0.657027 0.038000 0.050000\n0 0.474278 0.648506 0.038000 0.050000\n1 0.519095 0.387124 0.080619 0.040000\n2 0.547924 0.524220 0.038000 0.277615\n1 0.508360 0.652767 0.080165 0.040000\n2 0.479532 0.515671 0.038000 0.277672\n0 0.565464 0.350914 0.038000 0.050000\n0 0.638635 0.360126 0.038000 0.050000\n0 0.625268 0.585215 0.038000 0.050000\n0 0.556372 0.576603 0.038000 0.050000\n1 0.602049 0.355520 0.085171 0.040000\n2 0.631951 0.472671 0.038000 0.237089\n1 0.590820 0.580909 0.080895 0.040000\n2 0.560918 0.463759 0.038000 0.237689', 'val/test_2_f01225.txt': '0 0.199040 0.329551 0.038000 0.050000\n0 0.259551 0.323877 0.038000 0.050000\n0 0.267024 0.579326 0.038000 0.050000\n0 0.209146 0.584753 0.038000 0.050000\n1 0.229295 0.326714 0.072511 0.040000\n2 0.263287 0.451601 0.038000 0.267449\n1 0.238085 0.582040 0.069877 0.040000\n2 0.204093 0.457152 0.038000 0.267202\n0 0.256772 0.228898 0.038000 0.050000\n0 0.324536 0.222544 0.038000 0.050000\n0 0.330486 0.499759 0.038000 0.050000\n0 0.264876 0.505912 0.038000 0.050000\n1 0.290654 0.225721 0.079763 0.040000\n2 0.327511 0.361151 0.038000 0.289216\n1 0.297681 0.502835 0.077610 0.040000\n2 0.260824 0.367405 0.038000 0.289014\n0 0.325245 0.255569 0.038000 0.050000\n0 0.383733 0.250085 0.038000 0.050000\n0 0.385773 0.438411 0.038000 0.050000\n0 0.329442 0.451144 0.038000 0.050000\n1 0.354489 0.252827 0.070489 0.040000\n2 0.384753 0.344248 0.038000 0.200326\n1 0.357608 0.444777 0.068331 0.040000'}
KEEP_TRAIN_NEG = {'test_1_f00630.txt', 'test_1_f01225.txt', 'test_2_f00910.txt', 'test_1_f02100.txt', 'test_1_f00105.txt', 'test_2_f00455.txt'}


def _sanitize_3class_yolo_label_text(raw_text: str) -> str:
    kept_lines: list[str] = []
    for raw_ln in raw_text.splitlines():
        parts = raw_ln.strip().split()
        if len(parts) < 5:
            continue
        try:
            cls_id = int(float(parts[0]))
            cx, cy, bw, bh = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))
        except ValueError:
            continue
        if cls_id not in (0, 1, 2):
            continue
        if not (0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and 0.002 <= bw <= 1.0 and 0.002 <= bh <= 1.0):
            continue
        kept_lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
    return ("\n".join(kept_lines) + "\n") if kept_lines else ""


def prepare_clean_fpv_dataset(dataset_root: Path, reset_baseline: bool = False) -> None:
    """Xóa cache cũ, giữ nguyên nhãn tự mở rộng (trừ khi --reset-baseline) và làm sạch dòng nhãn lỗi."""
    lbl_root = dataset_root / "labels"
    if lbl_root.exists():
        for cache_p in lbl_root.glob("*.cache"):
            cache_p.unlink(missing_ok=True)
        for cache_p in lbl_root.rglob("*.cache"):
            cache_p.unlink(missing_ok=True)

    if reset_baseline:
        test_img_dir = dataset_root / "images" / "test"
        test_lbl_dir = dataset_root / "labels" / "test"
        test_img_dir.mkdir(parents=True, exist_ok=True)
        test_lbl_dir.mkdir(parents=True, exist_ok=True)
        for sp in ("train", "val"):
            lbl_dir = dataset_root / "labels" / sp
            img_dir = dataset_root / "images" / sp
            if not lbl_dir.exists():
                continue
            for lbl_p in sorted(lbl_dir.glob("*.txt")):
                key = f"{sp}/{lbl_p.name}"
                if key in CLEAN_POS_LABELS:
                    lbl_p.write_text(CLEAN_POS_LABELS[key] + "\n", encoding="utf-8")
                else:
                    lbl_p.write_text("", encoding="utf-8")
                    if sp == "train" and lbl_p.name not in KEEP_TRAIN_NEG:
                        img_p = img_dir / f"{lbl_p.stem}.jpg"
                        if img_p.exists():
                            shutil.move(str(img_p), str(test_img_dir / img_p.name))
                        shutil.move(str(lbl_p), str(test_lbl_dir / lbl_p.name))
        return

    for sp in ("train", "val"):
        img_dir = dataset_root / "images" / sp
        lbl_dir = dataset_root / "labels" / sp
        if not img_dir.exists():
            continue
        lbl_dir.mkdir(parents=True, exist_ok=True)
        imgs = sorted(list(img_dir.glob("*.jpg")) + list(img_dir.glob("*.jpeg")) + list(img_dir.glob("*.png")))
        for img_p in imgs:
            lbl_p = lbl_dir / f"{img_p.stem}.txt"
            if not lbl_p.exists():
                lbl_p.write_text("", encoding="utf-8")
            else:
                cleaned = _sanitize_3class_yolo_label_text(lbl_p.read_text(encoding="utf-8", errors="ignore"))
                lbl_p.write_text(cleaned, encoding="utf-8")


def is_valid_slot_model(pt_path: Path) -> bool:
    try:
        if not pt_path.is_file():
            return False
        if file_sha256(pt_path) == CAR_SHA256:
            return False
        # Verify 3-class classification head biases (445, 471, 497) have size == 3 and are trained (> -13.5)
        _has_valid_3class_head = False
        try:
            import zipfile as _zf
            import numpy as _np
            with _zf.ZipFile(pt_path, "r") as _z:
                for _bidx in ("445", "471", "497"):
                    _bname = f"best/data/{_bidx}"
                    if _bname in _z.namelist():
                        _arr = _np.frombuffer(_z.read(_bname), dtype=_np.float16)
                        if _arr.size != 3 or _np.all(_arr <= -13.5):
                            return False
                        _has_valid_3class_head = True
        except Exception:
            pass
        try:
            from ultralytics import YOLO
            m = YOLO(str(pt_path))
            return getattr(m, "task", None) == "detect" and model_names(m) == {
                0: "corner",
                1: "horizontal_line",
                2: "vertical_line",
            }
        except Exception:
            return _has_valid_3class_head
    except Exception:
        return False


def find_existing_slot_weights() -> list[Path]:
    search_roots = [
        ROOT / "2_MODELS" / "weights",
        ROOT / "weights",
        ROOT / "runs",
        Path.home() / "runs",
        Path.cwd() / "runs",
    ]
    found: list[Path] = []
    seen: set[str] = set()
    for sroot in search_roots:
        if not sroot.exists():
            continue
        for p in sorted(sroot.rglob("*.pt"), key=lambda x: x.stat().st_mtime, reverse=True):
            rp = str(p.resolve())
            if rp in seen:
                continue
            seen.add(rp)
            if p.name == "car-baseline-85cc33d3868c.pt":
                continue
            if is_valid_slot_model(p):
                found.append(p.resolve())
    return found


def save_slot_weights_to_config(slot_pt: Path) -> None:
    cfg_path = resolve_dual_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    cfg["slot_mode"] = "yolo"
    try:
        rel_pt = slot_pt.resolve().relative_to(cfg_path.parent.resolve())
        cfg["slot_weights"] = rel_pt.as_posix()
    except ValueError:
        cfg["slot_weights"] = str(slot_pt.resolve())
    fd, tmp = tempfile.mkstemp(dir=cfg_path.parent, prefix="dual-config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, cfg_path)
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()


def export_trained_slot_package(
    slot_pt: Path,
    source_pt: Path,
    export_onnx: bool = False,
) -> Path:
    """Xuất file model ô đỗ đã train ra gói ZIP độc lập + metadata JSON (+ ONNX nếu chọn)."""
    models_root = ROOT / "2_MODELS" if (ROOT / "2_MODELS").exists() else ROOT
    export_dir = models_root / "exported_slot_model"
    export_dir.mkdir(parents=True, exist_ok=True)

    exported_pt = export_dir / "parking_slot_yolo26n_best.pt"
    if slot_pt.resolve() != exported_pt.resolve():
        shutil.copy2(slot_pt, exported_pt)

    sha = file_sha256(exported_pt)
    size_mb = round(exported_pt.stat().st_size / (1024 * 1024), 3)

    onnx_path: Path | None = None
    if export_onnx:
        weights_onnx = resolve_weights_dir() / "parking_slot_yolo26n_best.onnx"
        try:
            from ultralytics import YOLO
            print("[EXPORT] Đang xuất mô hình ô đỗ sang định dạng ONNX (imgsz=640)...")
            model = YOLO(str(exported_pt))
            out_onnx = model.export(format="onnx", imgsz=640, simplify=True)
            if out_onnx and Path(out_onnx).is_file():
                onnx_path = export_dir / "parking_slot_yolo26n_best.onnx"
                if Path(out_onnx).resolve() != onnx_path.resolve():
                    shutil.copy2(out_onnx, onnx_path)
                weights_onnx.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(onnx_path, weights_onnx)
                print(f"[OK] Đã xuất file ONNX tại: {onnx_path} & {weights_onnx}")
        except Exception as exc:
            try:
                from yolo_onnx_exporter import convert_yolo_pt_to_onnx
                onnx_path = export_dir / "parking_slot_yolo26n_best.onnx"
                convert_yolo_pt_to_onnx(str(exported_pt), str(onnx_path))
                weights_onnx.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(onnx_path, weights_onnx)
                print(f"[OK] Đã xuất file ONNX (qua yolo_onnx_exporter) tại: {onnx_path} & {weights_onnx}")
            except Exception as exc2:
                print(f"[CẢNH BÁO] Không thể xuất ONNX tự động: {exc} / {exc2}")

    meta = {
        "model_type": "YOLO26n_FPV_Parking_Slot_3Class",
        "task": "detect",
        "classes": {
            "0": "corner",
            "1": "horizontal_line",
            "2": "vertical_line",
        },
        "weights_file": exported_pt.name,
        "sha256": sha,
        "size_mb": size_mb,
        "source_checkpoint": str(source_pt.resolve()),
        "exported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "onnx_file": onnx_path.name if onnx_path and onnx_path.is_file() else None,
    }
    meta_path = export_dir / "parking_slot_metadata.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = models_root / "parking_slot_yolo26n_trained_export.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(exported_pt, arcname="parking_slot_yolo26n_best.pt")
        zf.write(meta_path, arcname="parking_slot_metadata.json")
        cfg_p = resolve_dual_config_path()
        if cfg_p.is_file():
            zf.write(cfg_p, arcname="dual_config.json")
        yaml_path = resolve_dataset_root() / "parking_fpv_dataset.yaml"
        if yaml_path.is_file():
            zf.write(yaml_path, arcname="parking_fpv_dataset.yaml")
        if onnx_path and onnx_path.is_file():
            zf.write(onnx_path, arcname=onnx_path.name)

    print("=" * 76)
    print("[XUẤT FILE THÀNH CÔNG] Các file mô hình ô đỗ 3 lớp đã được xuất ra:")
    print(f"  1. File PyTorch (.pt) : {slot_pt}")
    print(f"  2. Thư mục xuất riêng : {export_dir}")
    print(f"  3. Gói ZIP đóng gói   : {zip_path}")
    print(f"  4. Mã băm SHA256      : {sha} ({size_mb} MB)")
    if onnx_path and onnx_path.is_file():
        print(f"  5. File ONNX (.onnx)  : {onnx_path}")
    print("=" * 76)
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tự động tìm, huấn luyện và xuất file model ô đỗ xe 3 lớp (corner, horizontal_line, vertical_line)"
    )
    parser.add_argument("--epochs", type=int, default=100, help="Số epochs huấn luyện nếu chưa có best.pt hoặc dùng --force-train")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", type=str, default="0")
    parser.add_argument("--base-model", type=str, default="yolo26n.pt")
    parser.add_argument("--force-train", action="store_true", help="Bắt buộc train mới từ 5_DATASETS/datasets/fpv_parking")
    parser.add_argument("--reset-baseline", action="store_true", help="Chỉ dùng khi muốn khôi phục dataset gốc 99 ảnh ban đầu")
    parser.add_argument("--export-onnx", action="store_true", help="Xuất thêm file .onnx bên cạnh file .pt và .zip")
    args = parser.parse_args()

    weights_dir = resolve_weights_dir()
    dataset_root = resolve_dataset_root()
    target_pt = weights_dir / "parking_slot_yolo26n_best.pt"

    if not args.force_train:
        print("[1/2] Đang quét tìm file trọng số ô đỗ 3 lớp (best.pt) đã train trên máy...")
        existing = find_existing_slot_weights()
        if existing:
            best_pt = existing[0]
            target_pt.parent.mkdir(parents=True, exist_ok=True)
            if best_pt.resolve() != target_pt.resolve():
                shutil.copy2(best_pt, target_pt)
            save_slot_weights_to_config(target_pt)
            print(f"[OK] Đã tìm thấy và đóng gói model ô đỗ tại: {target_pt}")
            print(f"     (Nguồn: {best_pt})")
            print("[OK] Đã cập nhật dual_config.json -> slot_mode='yolo'.")
            export_trained_slot_package(target_pt, best_pt, export_onnx=args.export_onnx)
            return 0

    data_yaml = dataset_root / "parking_fpv_dataset.yaml"
    if not data_yaml.is_file():
        print(f"[LỖI] Không tìm thấy dataset YAML tại: {data_yaml}")
        return 1

    print(f"[2/2] Bắt đầu huấn luyện mô hình ô đỗ 3 lớp từ {data_yaml}...")
    from config_and_types import HardwareTrainConfig
    from yolo26n_trainer_and_infer import YOLO26nParkingPipeline

    base_weights = args.base_model
    if not Path(base_weights).is_file():
        slot_pt_cand = weights_dir / "parking_slot_yolo26n_best.pt"
        yolo26_local = _this_dir / "yolo26n.pt"
        local_car_pt = weights_dir / "car-baseline-85cc33d3868c.pt"
        if is_valid_slot_model(slot_pt_cand):
            print(f"[INFO] Fine-tune trực tiếp từ model ô đỗ hiện có: {slot_pt_cand}")
            base_weights = str(slot_pt_cand)
        elif yolo26_local.is_file():
            base_weights = str(yolo26_local)
        elif local_car_pt.is_file():
            print(f"[INFO] Không tìm thấy '{base_weights}' cục bộ — sử dụng pretrained backbone có sẵn: {local_car_pt}")
            base_weights = str(local_car_pt)

    prepare_clean_fpv_dataset(dataset_root, reset_baseline=args.reset_baseline)
    # Lưu ý: giữ degrees <= 20 để không làm đảo trục horizontal_line (1) <-> vertical_line (2) khi xoay > 45 độ
    hw_cfg = HardwareTrainConfig(
        model_weights=base_weights,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        degrees=18.0,
        translate=0.12,
        scale=0.45,
        shear=2.0,
        perspective=0.0005,
        flipud=0.5,
        fliplr=0.5,
        mosaic=0.75,
        mixup=0.0,
    )

    fd_y, tmp_yaml_str = tempfile.mkstemp(prefix="dsmart-fpv-data-", suffix=".yaml")
    tmp_yaml_path = Path(tmp_yaml_str)
    try:
        with os.fdopen(fd_y, "w", encoding="utf-8") as yf:
            yf.write(
                f"path: {dataset_root.resolve().as_posix()}\n"
                "train: images/train\n"
                "val: images/val\n"
                "test: images/test\n"
                "nc: 3\n"
                "names:\n"
                "  0: corner\n"
                "  1: horizontal_line\n"
                "  2: vertical_line\n"
            )
        pipeline = YOLO26nParkingPipeline(model_weights=base_weights, hw_config=hw_cfg)
        pipeline.train_on_acer_nitro_v15(
            data_yaml=tmp_yaml_path,
            project_dir=str(ROOT / "runs" / "fpv_parking_yolo26n"),
            exp_name="exp",
        )
    finally:
        tmp_yaml_path.unlink(missing_ok=True)

    trained_candidates = sorted(
        (ROOT / "runs" / "fpv_parking_yolo26n").rglob("best.pt"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if trained_candidates:
        best_pt = trained_candidates[0]
        target_pt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_pt, target_pt)
        save_slot_weights_to_config(target_pt)
        print(f"[HOÀN TẤT] Đã lưu file weight ô đỗ đã train tại: {target_pt}")
        print("[HOÀN TẤT] Đã tự động cấu hình 2_MODELS/dual_config.json sử dụng model vừa train!")
        export_trained_slot_package(target_pt, best_pt, export_onnx=args.export_onnx)
        return 0

    print("[CẢNH BÁO] Quá trình train kết thúc nhưng không tìm thấy best.pt.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
