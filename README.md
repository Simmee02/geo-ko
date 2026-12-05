# geo-ko

내 사이트가 AI 검색 답변에 얼마나 잘 노출되는지 측정하는 Claude Code 스킬입니다.
OpenAI API로 답변을 수집해 사이트의 언급·인용·추천 여부를 확인합니다.

## Background

기존 GEO 도구는 두 가지가 아쉬웠습니다.

1. **영어 중심의 평가 기준** — 같은 내용도 한국어로 쓰면 점수가 낮게 나오는 경우가 있습니다.
2. **실제 답변 없이 추정한 점수** — 페이지만 보고 추정해서, 실제 답변이 바뀌었는지 알 수 없습니다.

## Features

- **실제 답변 수집** — 같은 질문을 반복해서 묻고 답변 원문을 저장합니다.
- **준비도와 실제 노출 구분** — 사이트 준비도와 답변 속 언급·인용·추천 여부를 따로 확인합니다.
- **한국어에 맞춘 점검** — 한국어 문장과 한국 사용자 말투로 점검합니다.
- **한국어·영어 비교** — 같은 질문을 두 언어로 물어 비교합니다.
- **개선 전후 비교** — 대조군과 함께 콘텐츠 수정 전후의 변화를 확인합니다.

## Quick Start

Git, Python 3, Claude Code가 설치된 환경에서 아래 명령을 실행하세요.

```bash
git clone https://github.com/Simmee02/geo-ko.git ~/.claude/skills/geo-ko
python3 -m venv ~/.claude/skills/geo-ko/.venv
source ~/.claude/skills/geo-ko/.venv/bin/activate
python3 -m pip install -r ~/.claude/skills/geo-ko/requirements.txt
claude
```

개인 스킬 폴더에 설치하므로 여러 프로젝트에서 사용할 수 있습니다. 새 터미널에서는 위의 `source` 명령으로 가상환경을 활성화한 뒤 `claude`를 실행하세요. 위 명령은 macOS·Linux 기준입니다.

Claude Code에서 준비도 점검을 요청하세요. API 키 없이 시작할 수 있습니다.

```text
/geo-ko audit https://example.com
```

실제 답변의 노출도까지 확인하려면:

```text
https://example.com의 AI 노출도를 Quick 모드로 측정해 줘
```

실제 답변을 측정하려면 `OPENAI_API_KEY`가 필요합니다. 실행 전에 호출 수를 보여주고, 승인해야 시작합니다.

## 측정 모드

| 모드 | 질문 수 | 질문당 반복 |
|---|---:|---:|
| Quick | 5 | 3 |
| Standard | 10 | 5 |
| Research | 20 | 10 |

언어를 둘 다 고르면 호출 수가 2배, 전후 비교는 다시 2배가 됩니다.

## 점수

- **준비도 (0~100)**: 사이트가 AI에 인용될 준비가 됐는지. 76점은 자동, 24점은 기준표로 판단합니다.
- **추천 점수 (0~100)**: 답변 중 내 사이트를 분명히 추천한 비율. 언급·인용은 따로 보여줍니다.

자세한 기준은 [references/scoring.md](references/scoring.md)에 있습니다.

## 폴더 구조

```
SKILL.md        스킬 본체
references/     단계별 상세 지침
scripts/        점검·질의·추출·통계 스크립트
runs/<도메인>/   측정 결과 (실행하면 생성)
```

## 한계

- API 답변은 ChatGPT 앱 답변과 다를 수 있습니다.
- 전후 차이에는 모델 변경 같은 다른 요인도 섞입니다.
- 점수 가중치는 설계 선택이며, 검증 중입니다.

## 라이선스

MIT. 구조와 일부 점검 방식은 [geo-seo-claude](https://github.com/zubair-trabzada/geo-seo-claude)를 참고했습니다.
