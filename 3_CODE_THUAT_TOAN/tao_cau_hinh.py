"""Run on your computer, never on K230. Copy only literal settings without executing the old program."""
from pathlib import Path
import ast, sys, os

def migrate(old, dest):
    names = {'WIFI_SSID','WIFI_PASSWORD','WIFI_PROFILES','WEB_SERVER_URL','DEVICE_KEY','BOARD_ID'}
    values = {}
    for stmt in ast.parse(old.read_text(encoding='utf-8-sig')).body:
        if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name):
            name=stmt.targets[0].id
            if name in names:
                try:
                    val=ast.literal_eval(stmt.value)
                except (ValueError,TypeError):
                    continue
                if isinstance(val,str) or (name=='WIFI_PROFILES' and isinstance(val,(list,tuple))):
                    values[name]=val
    if not all(values.get(x) for x in ['WEB_SERVER_URL','DEVICE_KEY','WIFI_SSID']):
        raise SystemExit('Thiếu cấu hình cũ. Hãy điền parking_local.example.py rồi lưu thành k230_local.py.')
    template=Path(__file__).with_name('parking_local.example.py').read_text(encoding='utf-8')
    lines=[]
    for line in template.splitlines():
        name=line.split('=',1)[0].strip()
        lines.append(name+' = '+repr(values[name]) if name in values else line)
    with os.fdopen(os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8') as out:
        out.write('\n'.join(lines)+'\n')

if __name__=='__main__':
    if len(sys.argv)!=2:
        raise SystemExit('python tao_cau_hinh.py "duong-dan-den-file-cu.py"')
    try:
        migrate(Path(sys.argv[1]),Path('k230_local.py'))
    except (OSError,SyntaxError,UnicodeError):
        raise SystemExit('Không đọc được file cũ hoặc k230_local.py đã tồn tại. Không ghi đè.')
    print('Đã tạo k230_local.py. Kiểm tra URL, khóa và 5 chân SPI trước khi bật E01.')
