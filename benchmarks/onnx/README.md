# ONNX 변환 (Stage 3a)

기존 YOLOv5 모델 2개(앞유리 `default.pt`, 스티커 `last.pt`)를 **그대로** ONNX로 바꾸고, 파일이 올바르게 만들어졌는지와 ONNX Runtime(CPU)에서 실행되는지만 확인한다.
**재학습·모델 교체·성능/정확도 비교는 하지 않는다.** 비교는 Stage 3b(실제 EC2)에서 한다. 운영 코드·`backend/requirements.txt`는 바꾸지 않았다.

## 변환 조건 (고정)
| 항목 | 값 |
|---|---|
| 입력 | 동적 shape: `images [batch, 3, height, width]` (예시 입력 640×640) |
| 정밀도 | FP32 (`--half` 안 씀) |
| opset | 17 |
| simplify | 끔 (onnxslim 미사용) |
| 장치 | CPU |
| YOLOv5 | 저장소 루트 `yolov5/`(Git 제외) 커밋 `4add2af` — 다르면 스크립트가 중단 |
| 가중치 선택 | yolov5 `attempt_load`와 같이 `ema`가 있으면 ema, 없으면 `model` (앞유리=`model`, 스티커=`ema`) |

동적 shape로 내보낸 이유: 현재 PyTorch 경로(`AutoShape`)는 이미지마다 가로·세로를 32의 배수로 맞춘 **직사각형** 입력을 만든다. 정적 640×640은 전처리와 연산량이 달라진다.
출력은 `output0 [batch, anchors, 6]` (x, y, w, h, objectness, 클래스 1개)이며 **NMS는 그래프 밖**이다(Stage 3b 어댑터가 현재와 같은 규칙으로 구현).

## 재현
```powershell
# 저장소 루트에서. 격리 환경이라 backend/venv 는 건드리지 않는다.
python -m venv benchmarks/onnx/.venv
benchmarks/onnx/.venv/Scripts/python -m pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cpu
benchmarks/onnx/.venv/Scripts/python -m pip install -r benchmarks/onnx/requirements.txt   # 전체 고정 목록: requirements.lock.txt

benchmarks/onnx/.venv/Scripts/python benchmarks/onnx/export_models.py   # backend/models/onnx/*.onnx + manifest.json
benchmarks/onnx/.venv/Scripts/python benchmarks/onnx/verify_onnx.py     # 실행 확인, 결과를 manifest 의 verification 에 기록
```
- `.pt` 원본은 읽기만 한다(임시 폴더에 복사해서 변환, 변환 전후 SHA-256 대조). 출력 파일이 이미 있으면 덮어쓰지 않고 중단한다(`--force`로만).
- 모델 파일(`.pt`, `.onnx`)은 Git에 없다. 해시·크기·조건은 `manifest.json`에 있다.

## 확인하는 것 / 하지 않는 것
- 확인: `onnx.checker`, 입출력 이름·동적 축, 메타데이터(stride, 클래스 이름), 원본·변환 파일 해시, `CPUExecutionProvider`만 사용,
  정사각형 640×640, 직사각형 480×640·640×384, 작은 크롭 128×192, 배치 2, 실제 사진 letterbox 입력에서 출력 shape = `(batch, 기대 anchors, 6)`이고 NaN/Inf 없음.
- 하지 않음: 속도·메모리 측정, 박스 정확도, PyTorch 결과와의 일치, 최종 판정 일치율.
- 같은 명령을 다시 실행하면 이 환경(Windows, 위 버전)에서는 바이트 단위로 같은 `.onnx`가 나왔다(해시 동일). 다른 OS·버전에서도 같다는 보장은 없다.

## 한계
- Windows 11 / CPU(i5-10210U)에서 만든 것이다. 다른 환경에서 만든 `.onnx`는 해시가 다를 수 있다.
- 체크포인트가 Linux에서 저장돼 Windows에서는 `PosixPath` 우회가 필요하다(스크립트에 포함, 체크포인트는 수정하지 않음).
- onnxruntime 1.32.0 + numpy 2.5.2 조합은 이 격리 환경에서만 확인했다. 운영 Worker 이미지(Stage 3b에서 결정)에서는 다시 확인해야 한다.
