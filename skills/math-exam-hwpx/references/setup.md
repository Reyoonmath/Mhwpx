# Windows 환경

Codex의 터미널이 한글을 설치한 사용자 계정에서 로컬 프로세스를 시작할 수 있어야 한다. 원격 Linux 작업 환경에서는 PDF 판독과 원고 작성까지 진행할 수 있다. 한글은 Windows COM 서버 등록과 해당 비트 수의 파일 접근 승인 DLL을 사용한다. DLL은 한컴 공식 배포처에서 받아 해당 계정에 등록한다. 기본 등록명은 `FilePathCheckerModuleExample`이며 다른 이름은 `FIGUREPREP_HWP_MODULE`로 지정한다. [한컴 Automation 안내](https://developer.hancom.com/hwpautomation)

64비트 Python 3.12를 사용한다. Codex 제공 런타임, Windows Python 런처, PATH 순으로 호환되는 인터프리터를 찾는다. 스킬 폴더의 `run.ps1 setup`은 기본적으로 사용자 LocalAppData 아래 전용 venv를 만들고 고정 버전 패키지를 설치한다. `MATH_EXAM_PYTHON`은 기본 Python 실행 파일, `MATH_EXAM_ENV`는 사용할 전용 venv 폴더다. `run.ps1 doctor`는 등록과 작도용 글꼴을 확인한다. 본문 서체는 한글 설치 시 제공되는 신명 중명조 등 모고 서체를 설치하고 실제 인쇄 출력을 확인한다. 글꼴, 한글, 승인 DLL은 이 저장소에 포함하지 않는다.

도판이 있으면 Tectonic 실행 파일을 PATH에 두거나 `FIGUREPREP_TECTONIC`으로 지정한다. TikZ 패키지를 포함한 첫 TeX 번들 다운로드에는 네트워크가 필요하다. 기존 번들 캐시는 `TECTONIC_CACHE_DIR`로 지정할 수 있다. 작도용 등록 글꼴 파일은 Windows Fonts 폴더의 HYHWPEQ.TTF 및 malgun.ttf이다. [Tectonic 설치](https://tectonic-typesetting.github.io/en-US/install.html)

Codex 샌드박스가 한글 COM이나 네트워크를 차단하면 해당 setup 또는 build 실행에만 권한을 요청한다. 빈 작업 폴더에서 다시 실행할 수 있다. 원본을 덮어쓰지 않는다.
