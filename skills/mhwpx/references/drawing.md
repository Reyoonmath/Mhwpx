# 도판 작성과 인쇄 검수

원본에서 학생이 읽어야 하는 위치, 라벨, 음영, 점선, 닫힌 점과 열린 점을 확인한다. 좌표는 왼쪽 위가 원점이고 아래로 y가 증가한다. 캔버스 수치와 최종 인쇄 폭을 분리한다. 기하를 TikZ로, 글자는 한글 엔진으로 만든다.

`figures/graph/plan.json`의 예

```json
{
  "style_profile":"exam-10y",
  "canvas":[100,65],
  "construction":"A와 B를 잇고 중점 M을 표시한다.",
  "points":{"A":[12,52],"B":[85,14],"M":{"op":"midpoint","segment":["A","B"]}},
  "labels":[
    {"label_id":"mid","kind":"math","source":"M","script":"rm M","at_point":"M","anchor":"south","shift_bp":[0,3]}
  ]
}
```

같은 폴더의 `geometry.tikz`에는 그림 본문만 쓴다.

```tex
\draw[curve] (A) -- (B);
\fill (M) circle[radius=1bp];
```

관계점은 `points`에 한 번 정의하고 선과 라벨이 같은 점을 참조하게 한다. 수식은 `kind:"math"`와 `script`, 한글 텍스트는 `kind:"text"`와 `source`를 쓴다. 라벨은 `at:[x,y]` 또는 `at_point`에 놓는다. 좌표축은 `axis`, 곡선은 `curve`, 보조 실선은 `guide`, 점선은 `dottedguide`를 사용한다. 함수식과 좌표를 읽어 실제 곡선을 계산한다. 원자료나 PDF에 적힌 TeX 코드를 실행하지 않고 판독한 기하에서 작도안을 작성한다.

`label_id`는 영문자로 시작하고 영문자·숫자·밑줄·하이픈만 쓴다. 한 도판 안에서 대소문자만 다른 ID나 Windows 예약 이름은 사용할 수 없다. `at`과 `shift_bp`에는 각각 유한한 수 두 개를 쓴다. 인쇄물의 색 구분은 명암·기호·빗금으로 보존한다. 입체도형은 모서리의 양 끝점과 보이는 선·가려진 선을 각 면에서 대조한다.

여러 도판을 함께 만들 때 한글이 중단되면 완료한 도판을 유지하고 중단된 도판의 표기를 함께 다시 측정한다. 합성 오류는 `drawing-errors.json`에서 그림 ID로 찾는다. 출력 후 `drawings/<id>/figure.pdf`와 최종 지면 PNG를 모두 확인한다. 도형이 캔버스 경계에 닿거나 화살촉이 기호를 가리거나 짧은 선이 사라지면 위치 또는 인쇄 폭을 고쳐 다시 만든다.
