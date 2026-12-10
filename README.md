# math-exam-hwpx

시험지 PDF를 주면 Codex가 인쇄된 문제와 필기를 구분해 읽고, 그림을 다시 그린 뒤 본문과 수식을 편집할 수 있는 HWPX를 만든다. 설치 단위는 Codex 스킬 하나다. 각 사용자의 작업 폴더에서 작동한다.

## Codex에 설치

Codex에 다음과 같이 요청한다.

> GitHub의 Reyoonmath/math-exam-hwpx 스킬을 설치해줘.

Node.js 22.20 이상이 있는 경우에는 작업 폴더의 터미널에서 다음 한 줄로 설치할 수 있다. 모든 프로젝트에서 사용하려면 `-g`를 추가한다.

```powershell
npx skills add Reyoonmath/math-exam-hwpx -a codex -y
```

설치 후 스킬을 사용할 수 있는 새 턴에서 자신의 시험지 PDF를 첨부하고 요청한다.

> $math-exam-hwpx 이 시험지를 편집 가능한 HWPX로 만들어줘. 필기와 정답 체크를 제외하고 원래 문항 번호, 배점, 논술형을 유지해줘.

## 첫 실행 환경

최종 인쇄 지면까지 검수하려면 데스크톱 한글이 설치된 Windows 계정과 한글 Automation 파일 접근 승인 모듈이 필요하다. 그림을 포함하면 Tectonic과 등록된 수식·한글 글꼴도 사용한다. 스킬의 `run.ps1 setup`이 전용 Python 환경을 구성하고 `doctor`가 설치 상태를 확인한다. [환경 준비 안내](skills/math-exam-hwpx/references/setup.md)

## 어떻게 재현하는가

PDF 페이지별 이미지·텍스트 → Codex 판독 원고와 도판 작도안 → TikZ 도형과 한글 라벨 → 모고조판 글꼴·문단·수식 서식 → 한글 저장 및 재열기 → 전 페이지 원본 대조 순서로 진행한다. PDF에서 조건과 그림을 판독하는 일은 Codex가 수행한다. 같은 판독 결과를 다시 조판하려면 PDF, 원고 JSON, 도판별 `plan.json`과 `geometry.tikz`를 함께 보관한다. 배점과 문항 형식은 입력 원고에서 가져온다.

저장소를 내려받았다면 다음 PowerShell 명령으로 예제를 재현할 수 있다. 출력 폴더는 매번 새 경로를 쓴다.

```powershell
$runner = (Resolve-Path .\skills\math-exam-hwpx\run.ps1).Path
& $runner setup
& $runner doctor
& $runner inspect .\examples\practice.pdf --out .\sample-source
& $runner build .\examples\practice.pdf .\examples\exam.json --out .\sample-output
```

`sample-output/exam.hwpx`가 한글에서 다시 저장한 문제지다. 같은 폴더의 `print.pdf`, `review/page-*.png`, `checks.json`으로 페이지 수, 수식 유지, 그림 및 인쇄 지면을 확인한다.

예제 PDF는 이 스킬을 위해 제작한 두 쪽짜리 평가다. 첫 쪽은 체크가 있는 스캔이며 둘째 쪽에는 텍스트층이 있다. 예제에 사용된 Noto Sans KR에는 [SIL Open Font License](examples/NotoSansKR-OFL.txt)가 적용된다. 한글과 상용 글꼴은 사용자 PC의 설치본을 사용한다.

## 검증 범위

Windows의 별도 Python 가상환경과 한글 Automation 11.0.0.8808에서 예제를 재현했다. 예상 결과는 2쪽, 2문항, 본문 수식 개체 10개와 재작도한 그래프 1개다. 인쇄본을 대조할 때는 첫 쪽의 두 절편과 선지 다섯 개, 필기 체크 제거, 둘째 쪽의 논술형 머리말과 배점 및 답안 공간을 확인한다.

별도 비공개 원고로 2단 6쪽, 20문항, 본문 수식 개체 275개, 도판 3개의 저장·재열기도 점검했다. 두 검증은 같은 Windows PC에서 진행했다. 다른 한글 버전이나 글꼴 구성에서의 줄바꿈과 쪽 배치는 각 사용자의 인쇄본에서 확인한다.
