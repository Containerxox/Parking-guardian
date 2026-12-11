# PyTorch 기준 동치 시험 (보존용, R6-4)

R6-4 에서 운영 코드의 PyTorch 추론(`YoloInference`)을 제거했다. 아래 시험은 **ONNX 변환·전후처리가 PyTorch(yolov5) 결과와 같다**는 것을 보이던 자료로,
PyTorch 와 yolov5 소스·원본 체크포인트(.pt)가 필요해 CI 에서는 원래도 건너뛰었다. 이 폴더의 파일은 제거 직전 버전의 복사본이며 **현재 코드에서는 실행되지 않는다**
(`YoloInference` 를 import 한다).

재현하려면 보존 태그를 체크아웃한다.

    git checkout pre-r6-4-pytorch        # R6-4 이전: PyTorch·ONNX 두 방식이 모두 있는 마지막 커밋
    # backend/models/default.pt, last.pt, ../yolov5 (ultralytics/yolov5 4add2af) 준비 후
    cd backend && pytest tests/test_onnx_equivalence.py tests/test_onnx_real.py

- `test_onnx_equivalence.py`  numpy 전후처리(onnx_yolo.py)와 yolov5 AutoShape 의 입력 텐서·NMS·박스 일치
- `test_onnx_real.py`  실제 .onnx 모델: 샘플 사진 판정 일치, PyTorch 와 같은 박스, 원시 출력 차이 < 5e-3
- `test_inference_entrypoints.py`  PyTorch 스레드 설정 시험(참고)

모델 변환 스크립트와 결과 자료는 `../export_models.py`, `../manifest.json`, `../README.md`, 성능 비교는 `../../r6/` 와 `capston/docs/r6-onnx/`(로컬)에 있다.
