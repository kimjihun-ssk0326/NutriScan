"""NutriScan: 찍으면 체험 계정으로 바로 로그인되는 QR 만들기 (발표 마지막 장용)

먼저 scripts\\demo-user.ps1 로 체험 계정과 비밀번호를 만든다.
그다음 저장소 루트(C:\\Users\\kimji\\Documents\\NutriScan)에서:

  python -m pip install "qrcode[pil]"
  python scripts\\demo-qr.py

- 비밀번호는 화면에 보이지 않게 입력받고, 파일이나 화면에 따로 남기지 않는다.
- QR 그림 안에는 비밀번호가 들어 있다. 발표 화면에만 쓰고, 발표가 끝나면
  demo-user.ps1 -Disable 로 계정을 막는다 (그러면 QR도 더는 로그인되지 않는다).
"""

import getpass
import os
import sys
from urllib.parse import quote

try:
    import qrcode
except ImportError:
    sys.exit('qrcode가 없습니다. 먼저 실행하세요:  python -m pip install "qrcode[pil]"')

SITE = 'https://d1u3kn8i3g3gz1.cloudfront.net/'

password = getpass.getpass('체험 계정 비밀번호 (화면에 안 보임): ')
if len(password) < 8:
    sys.exit('비밀번호가 너무 짧습니다. demo-user.ps1에서 정한 비밀번호를 넣어 주세요.')

url = SITE + '#demo=' + quote(password, safe='')

qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=16, border=2)
qr.add_data(url)
qr.make(fit=True)
image = qr.make_image(fill_color='#0B3D26', back_color='white')

def desktop_folder():
    # 바탕화면 위치는 OneDrive·한글 이름(바탕 화면) 등으로 PC마다 달라서 Windows에 직접 묻는다
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and os.path.isdir(buf.value):
            return buf.value
    except Exception:
        pass
    return os.path.expanduser('~')


out = os.path.join(desktop_folder(), 'nutriscan-demo-qr.png')
image.save(out)
if hasattr(os, 'startfile'):
    os.startfile(out)

print('저장했습니다:', out)
print('휴대폰 카메라로 찍어서 로그인된 화면이 나오는지 먼저 확인하세요.')
