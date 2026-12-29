# Theo dõi nguy cơ ngập

Xem [NGAP_3D.md](NGAP_3D.md) về dữ liệu đo mưa, giám sát bản tin quét và giới hạn xác nhận ngập. Bản hiện tại không có kịch bản mưa thủ công.

Bảng Hà Nội gồm 31 điểm dự báo. Nguồn chính là Open-Meteo, dự phòng trên máy chủ là MET Norway. Tải lại dự báo tối đa 15 phút một lần và khi sang giờ mới. Bảng dự báo tách biệt với số đo trạm và GPS của xe. Nhiều địa điểm có thể cùng một ô dự báo. Tọa độ gửi tới nguồn mưa hiện tại làm tròn tới 0,001°, còn dự báo theo giờ làm tròn tới 0,01°. Tọa độ chọn bãi và so khớp UAV dùng độ chính xác của biểu mẫu.
