애쉬 크라운 독립 웹 테스트판
세 ZIP을 같은 위치에 풀어 Ash-Crown-Web 폴더를 합치세요.
index.html 옆에 assets, css, js 폴더가 있어야 합니다.

PC에서 index.html을 브라우저로 열어 빠르게 확인할 수 있습니다.
저장과 반복 테스트에는 아래 로컬 서버 사용을 권장합니다.
Python 3가 설치된 PC에서 이 폴더 안에 터미널을 열고 실행하세요.
Windows
py -m http.server 8765 --bind 127.0.0.1
macOS / Linux
python3 -m http.server 8765 --bind 127.0.0.1

같은 PC의 브라우저에서 http://127.0.0.1:8765/ 접속
서버 종료는 Ctrl+C

저장은 브라우저와 접속 주소별로 분리됩니다. 기존 미니앱 저장은 자동 이전되지 않습니다.
같은 브라우저와 주소를 계속 사용하시고 사이트 데이터를 지우지 마세요.
