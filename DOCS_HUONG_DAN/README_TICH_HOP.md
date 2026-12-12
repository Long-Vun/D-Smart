# D-SMART-PARK: giữ nguyên ô đỗ, thêm model xe

Gói này bổ sung model xe hiện có và lớp kết nối hai nhánh vào dự án bạn gửi.
Không train lại, không thay trọng số xe, không sửa bảy file ô đỗ gốc.

## Đã bổ sung

- `weights/car-baseline-85cc33d3868c.pt`: trọng số nhận diện xe có sẵn trong bản web V5.1, một lớp `car`. Đây là baseline đang có, không phải model mới được train hoặc được chứng minh tốt nhất trên hai video mới.
- `vehicle_detector.py`: nạp model một lần, kiểm tra SHA256/task/class, trả bbox xe theo tọa độ ảnh gốc.
- `slot_adapter.py`: gọi nhánh ô đỗ hiện có, kiểm tra đúng file và đúng loại model trước khi chạy.
- `dual_pipeline.py`: nhận cùng một frame BGR, chạy hai nhánh trên bản sao của ảnh gốc, trả JSON cùng frame_id/timestamp. Không dùng ảnh đã vẽ ô đỗ làm đầu vào model xe.
- `dual_cli.py`: kiểm tra model và xuất ảnh/video + JSON review; không cần `cv2.imshow`.
- `PROMPT_WEB.md`: prompt đầy đủ để tích hợp vào web hiện có.
- `tests/`, `preservation_manifest.json`, `verify_preserved.py`: kiểm tra dữ liệu trả về và xác minh phần cũ không đổi.

## Quan trọng: ZIP đầu vào không có trọng số ô đỗ

ZIP bạn gửi chỉ có bảy file Python. Nhánh ô đỗ trong gói này dùng model **detect** với ba lớp:

| ID | Tên lớp |
|---|---|
| 0 | corner |
| 1 | horizontal_line |
| 2 | vertical_line |

Nó không dùng định dạng YOLO Pose bốn keypoint hoặc model segmentation trước đây. Không chọn nhầm `best.pt` Pose/Seg hoặc model xe cho ô đỗ.

Có hai chế độ được chọn rõ ràng:

- `yolo`: chọn file `.pt` corner/line hiện có. Adapter giữ nguyên cách gọi `predict_frame` và bộ giải hình học. Không tự quét thư mục để lấy `best.pt` mới nhất.
- `geometry`: chạy chính thuật toán hình học/vạch sơn trong `geometry_validator.py` với danh sách detection rỗng. Đây là **chế độ không có YOLO ô đỗ**, không được hiển thị là đã nạp model ô đỗ. Chỉ dùng khi bạn chủ động chọn chế độ này.

Ở chế độ YOLO, gói chạy chung gọi `predict_frame` từng frame. Đường chạy video và LK tracking gốc vẫn nằm nguyên trong file gốc, nhưng adapter này không gọi `predict_video_or_stream` hoặc sử dụng lại các track cũ. Không khẳng định đã giữ nguyên hành vi tracking của CLI video cũ.

## Chạy trên Windows

1. Giải nén toàn bộ vào một thư mục mới. Không chạy lệnh trực tiếp trong ZIP.
2. Chạy `0_KIEM_TRA_GIU_NGUYEN.cmd`: xác minh bảy file gốc và trọng số xe.
3. Chạy `1_CHON_MODEL_O_DO.cmd`: chọn `.pt` ô đỗ đúng ba lớp, hoặc chủ động chọn chế độ hình học.
4. Chạy `2_KIEM_TRA_MODEL.cmd`: xem nhánh nào sẵn sàng, nhánh nào lỗi.
5. Chạy `3_REVIEW_XE_VA_O_DO.cmd`, chọn ảnh/video. Kết quả lưu dưới `dual_runs/review-...`.

Kết quả ảnh: `review.jpg`, `result.json`.
Kết quả video: `review.mp4`, `results.jsonl`, `report.json`.
Đây là xử lý review offline; thời gian xuất tùy phần cứng và độ dài video, không phải trình phát realtime.
Video xuất có cả khung xe và polygon ô đỗ trên đúng frame đã suy luận.

Có thể chạy ngắn trước trong PowerShell tại thư mục gói:

```powershell
py -3.10 dual_cli.py --source "E:\Videos\test 1.mp4" --max-frames 30
```

Nếu thiếu GPU hoặc muốn chẩn đoán CPU:

```powershell
py -3.10 dual_cli.py --check --device cpu
```

Giữ Python 3.10, Torch/CUDA và Ultralytics đang hoạt động trên laptop. Gói không tự cài lại môi trường và không tự nâng phiên bản. Nếu báo thiếu thư viện, kiểm tra đúng Python bằng:

```powershell
py -3.10 -c "import sys, torch, ultralytics, cv2, numpy; print(sys.executable); print(torch.__version__, ultralytics.__version__); print('CUDA:', torch.cuda.is_available())"
```

## Quy tắc kết quả và cảnh báo

- `counts.vehicles`: số xe phát hiện trong frame, không phải tổng xe duy nhất đã đi qua bãi.
- `counts.visible_slots`: số ô được nhánh hiện tại xác nhận trong frame, không phải tổng sức chứa bãi. Thuật toán ô đỗ gốc thiên về vạch và khoảng nền trống; không bảo đảm phát hiện tất cả ô đang bị xe che.
- `occupancy` luôn là `unknown` trong bản tích hợp review này.
- `occupancy_evidence=vehicle_overlap_candidate` chỉ là gợi ý giao nhau giữa bbox xe và polygon ô đỗ, chưa phải quyết định có xe đỗ.
- `no_vehicle_detected` không có nghĩa ô chắc chắn trống.
- `association_ambiguous=true` khi một xe khớp nhiều ô hoặc một ô khớp nhiều xe.
- `free_confirmed` và `occupied_confirmed` là `null`. Web cần hiển thị “Chưa xác nhận”, không đổi `null` thành 0.
- `alerts=[]`, `alerting_enabled=false`: chưa phát cảnh báo tự động. Không thể cam kết không báo ảo chỉ bằng thêm một model.
- Một nhánh lỗi: `status=degraded`; nhánh còn lại vẫn trả kết quả hiện tại. Nhánh lỗi có count `null`, không dùng kết quả cũ làm kết quả mới.
- `slot_summary_raw` giữ nguyên mô tả từ code gốc để chẩn đoán. Không dùng lời khẳng định “ô trống” trong chuỗi này để suy ra occupancy.

Ngưỡng liên kết tạm thời: tâm bbox nằm trong polygon, phần giao chiếm ít nhất 35% bbox xe và 15% polygon ô đỗ. Bbox trục ngang/dọc có thể phủ dư khi UAV xoay; các ngưỡng này chưa được hiệu chỉnh bằng nhãn thực tế.

## Sử dụng trong backend

Trong môi trường worker có thư mục gói trên đường dẫn import:

```python
from pathlib import Path
from dual_cli import read_config, create_pipeline

pipeline = create_pipeline(read_config(Path('dual_config.json')))
# frame_bgr là uint8 HxWx3, ảnh gốc chưa vẽ overlay.
result = pipeline.process_frame(frame_bgr, frame_id=123,
                                timestamp_ms=4100, stream_id='uav-01-session-1')
```

`process_frame` là hàm đồng bộ; gọi trong worker riêng, không chạy trên event loop HTTP.
Mỗi stream có một pipeline sống xuyên suốt; không khởi tạo cho mỗi request hoặc người xem.
Các adapter trong cùng tiến trình chia sẻ khóa để bảo vệ cache hình học gốc.
Đổi nguồn cần stream_id/session mới. Slot index và vehicle index chỉ có ý nghĩa trong frame đó, chưa phải ID theo dõi lâu dài.
Không tự lắp API upload/config nếu chưa bổ sung quyền truy cập và kiểm tra đường dẫn.

## Phạm vi giữ nguyên và kiểm thử

Bảy file gốc được so SHA256 với ZIP đầu vào. Cả file nguyên khối và bộ module tách đều được giữ nguyên. Nhánh mới gọi bộ module tách, không trộn hai implementation.

`main_cli.py train` gốc đang gọi `pipeline.train(...)`, trong khi lớp ở `yolo26n_trainer_and_infer.py` định nghĩa `train_on_acer_nitro_v15(...)`. Lỗi CLI train có sẵn này chưa sửa để tuân thủ giữ nguyên file ô đỗ; các lệnh review mới không gọi đường này.

Xem `VERIFICATION.json` để biết kiểm tra thực tế. Kiểm thử dùng model giả lập để kiểm tra ghép kết quả và lỗi; không thay cho đánh giá AI. Môi trường kiểm tra gói chưa có Torch/Ultralytics và đầu vào chưa có trọng số ô đỗ, nên chưa chạy hai model thật trên GPU hoặc đo độ chính xác/tốc độ laptop.

Không có dataset cũ hoặc video cũ được thêm vào. Model xe baseline được thêm lại theo yêu cầu tích hợp nhận diện xe; không được dùng nó để tạo nhãn ô đỗ tự động.
