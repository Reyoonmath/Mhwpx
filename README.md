# Mhwpx

수학 시험지 PDF에서 필기와 정답 체크를 걷어 내고 본문과 수식을 편집할 수 있는 한글 문제지를 만든다. 원문 번호·배점·논술형을 유지하고 그림은 다시 그려 넣는다. 다른 프로젝트의 설치 없이 스킬과 아래 실행 환경만으로 작동한다.

**2026.12.13 배포본**은 여러 그림의 한글 표기를 묶어서 처리하고, 독립적인 TikZ 합성에는 최대 두 프로세스를 사용한다. 한글을 다시 열어 문장·수식·그림 순서와 표 구조를 대조한다. 인쇄 지면에서 어절과 배점이 갈린 것으로 보이는 위치도 표시한다.

## Codex에 설치

Codex에 다음과 같이 요청한다.

> GitHub의 Reyoonmath/Mhwpx 스킬을 설치해줘.

Node.js 22.20 이상이 있는 경우에는 작업 폴더의 터미널에서 다음 한 줄로 설치할 수 있다. 모든 프로젝트에서 사용하려면 `-g`를 추가한다.

```powershell
npx skills add Reyoonmath/Mhwpx -a codex -y
```

설치 후 스킬을 사용할 수 있는 새 턴에서 자신의 시험지 PDF를 첨부하고 요청한다.

> $mhwpx 이 시험지를 편집 가능한 HWPX로 만들어줘. 필기와 정답 체크를 제외하고 원래 문항 번호, 배점, 논술형을 유지해줘.

## 첫 실행 환경

최종 인쇄 지면까지 검수하려면 데스크톱 한글이 설치된 Windows 계정과 한글 Automation 파일 접근 승인 모듈이 필요하다. 그림을 포함하면 Tectonic과 등록된 수식·한글 글꼴도 사용한다. 스킬의 `run.ps1 setup`이 전용 Python 환경을 구성하고 `doctor`가 설치 상태를 확인한다. [환경 준비 안내](skills/mhwpx/references/setup.md)

## 어떻게 재현하는가

PDF 페이지별 이미지·텍스트 → Codex 판독 원고와 도판 작도안 → TikZ 도형과 한글 라벨 → 모고조판 글꼴·문단·수식 서식 → 한글 저장 및 재열기 → 전 페이지 원본 대조 순서로 진행한다. PDF에서 조건과 그림을 판독하는 일은 Codex가 수행한다. 같은 판독 결과를 다시 조판하려면 PDF, 원고 JSON, 도판별 `plan.json`과 `geometry.tikz`를 함께 보관한다. 배점과 문항 형식은 입력 원고에서 가져온다.

저장소를 내려받았다면 다음 PowerShell 명령으로 예제를 재현할 수 있다. 출력 폴더는 매번 새 경로를 쓴다.

```powershell
$runner = (Resolve-Path .\skills\mhwpx\run.ps1).Path
& $runner setup
& $runner doctor
& $runner inspect .\examples\practice.pdf --out .\sample-source
& $runner preflight .\examples\practice.pdf .\examples\exam.json
& $runner build .\examples\practice.pdf .\examples\exam.json --out .\sample-output
& $runner verify .\examples\practice.pdf .\examples\exam.json --out .\sample-output
```

`inspect`와 `build`는 실행할 때마다 새 출력 폴더를 지정한다. `preflight`는 한글이나 TeX를 실행하지 않고 원본 해시·쪽과 문항 순서·수식 구분자·도판 입력을 점검한다. `build`에도 이 점검이 포함된다. `--workers 1`을 붙이면 도판을 하나씩 합성한다. `verify`는 기존 출력 폴더에 대해 실행한다.

| 파일 | 확인할 내용 |
|---|---|
| `exam.hwpx` | 한글에서 저장하고 다시 연 편집용 문제지 |
| `print.pdf`, `review/page-*.png` | 원본과 대조할 인쇄 지면 전체 |
| `review/pages.json` | 쪽별 문항 ID와 단 구성, 어절 갈림·배점 분리·단독 배점·배점 대조가 필요한 위치 |
| `checks.json` | 원본·원고·작도 파일의 SHA-256, 한글 재열기 결과, 도판 합성 작업 수, 쪽·수식·그림·표 개수 |

도판은 고해상도 이미지로 들어간다. 수정 시 [원고](skills/mhwpx/references/manuscript.md)와 [작도 파일](skills/mhwpx/references/drawing.md)을 고쳐 다시 만든다. `verify`는 원본·원고·작도 파일과 HWPX·인쇄 PDF·검수 목록·쪽별 이미지와 추출 텍스트가 제작 당시와 일치하는지 검사한다. 한글을 다시 실행하지 않는다. 출력 지면의 수식·어절·배점·선지·그림은 원본과 직접 대조한다. 자동 검사를 통과해도 `visual_review`는 `pending`으로 남는다.

예제 PDF는 이 스킬을 위해 제작한 두 쪽짜리 평가다. 첫 쪽은 체크가 있는 스캔이며 둘째 쪽에는 텍스트층이 있다. 예제에 사용된 Noto Sans KR에는 [SIL Open Font License](examples/NotoSansKR-OFL.txt)가 적용된다. 한글과 상용 글꼴은 사용자 PC의 설치본을 사용한다.

## 검증 범위

Windows의 별도 Python 가상환경과 한글 Automation 11.0.0.8808에서 예제를 재현했다. 예상 결과는 2쪽, 2문항, 본문 수식 개체 10개와 재작도한 그래프 1개다. 인쇄본을 대조할 때는 첫 쪽의 두 절편과 선지 다섯 개, 필기 체크 제거, 둘째 쪽의 논술형 머리말과 배점 및 답안 공간을 확인한다.

별도 비공개 원고로 2단 6쪽, 20문항, 본문 수식 개체 275개, 도판 3개의 저장·재열기도 점검했다. 두 검증은 같은 Windows PC에서 진행했다. 다른 한글 버전이나 글꼴 구성에서의 줄바꿈과 쪽 배치는 각 사용자의 인쇄본에서 확인한다.

저장소의 자동 테스트는 의존성을 설치한 Python에서 `python -B -X utf8 -m unittest discover -s tests`로 실행할 수 있다. 한글과 Tectonic이 필요한 실제 조판은 위 예제로 별도 확인한다.
