# R6 측정 도구 (PyTorch vs ONNX Runtime)

계획·조건·판단 기준은 `docs/R6_PLAN.md`(로컬 문서). 여기는 도구 사용법만 적는다. 모든 스크립트는 표준 라이브러리 + 앱 의존성(numpy, cv2, torch/onnxruntime)만 쓴다.

| 파일 | 하는 일 | 어디서 |
|---|---|---|
| `accuracy_compare.py` | 같은 사진·임계값으로 PyTorch/ONNX 판정 **일치도**, 라벨이 있으면 **정확도**(구분해서 보고) | 로컬(비용 0) |
| `bench_inference.py` | 모델 적재·워밍업·추론 시간(콜드 프로세스 N회, 웜 3회×100건), CPU·메모리·스로틀링 | 로컬 스모크 / EKS Pod 안(근거 수치) |
| `run_in_pod.py` | 위 두 스크립트를 실행 중인 컨테이너에서 stdin 으로 돌리고 결과를 가져온다 | EKS |
| `e2e_bench.py` | 실제 큐 경로의 콜드 스타트(Pod·노드·이미지 풀·모델 다운로드·Ready·첫 판정)와 처리량. **guard** 로 방식·단일 Worker 확인 | EKS (승인 후 `--execute`) |
| `cost_report.py` | 작업 1,000건당 EC2 비용(가동률 100% 하한, Scale-to-Zero burst 포함) | 로컬 |
| `test_r6.py` | 통계·비용·가드 계산 테스트(15개) | 로컬 |

## 실행 예
```powershell
# 일치도(정답 라벨 없음): 사진 4장 + 변형 6종, 임계값 -0.05 탐색
backend\venv\Scripts\python benchmarks\r6\accuracy_compare.py --images backend\uploads --augment 6 --probe-margin 0.05 --out docs\r6-onnx\raw\...
# 정확도까지: labels.csv (file,verdict ; verdict = violation|permitted|no_vehicle) 를 --labels 로
# 추론 시간(웜): 두 방식을 섞어 3회 x 100건, 스레드 1
backend\venv\Scripts\python benchmarks\r6\bench_inference.py warm --backends yolo,onnx --rounds 3 --n 100 --images <폴더> --threads 1 --out <폴더>
# 콜드(프로세스 단위): 방식마다 5회
backend\venv\Scripts\python benchmarks\r6\bench_inference.py cold --backends yolo,onnx --runs 5 --images <폴더> --threads 1 --out <폴더>
# Pod 안에서(근거 수치): Worker 를 KEDA 로 1개 고정한 상태에서
python benchmarks\r6\run_in_pod.py --exec "kubectl --context pg-dev -n parking-guardian exec -i <pod> -c inference-worker --" --images <폴더> --out <폴더> -- warm --backends onnx --rounds 3 --n 100 --threads 1
```
## 규칙
- 개발 PC 값은 동작 확인용이다. 보고서의 수치는 EKS 에서 잰 것만 쓴다.
- 읽지 못한 값은 `null`. 0 으로 채우지 않는다. 표본이 적으면(n<20) p95·p99 는 참고만 한다(n 을 함께 기록).
- Scale-to-Zero 직후 첫 작업은 Prometheus 히스토그램(rate)이 비어 NaN 이다 → 콜드 스타트·첫 추론은 `bench_inference cold`, Worker 로그의 preload 보고, `pg_model_first_inference_seconds`, `e2e_bench cold` 로 잰다.
- 클러스터를 바꾸는 일(방식 전환)은 Git(Config `components/experiment-onnx`)으로만 한다. `e2e_bench` 는 `--execute` 없이는 계획만 출력한다.

## R6-4 이후 사용 범위
R6-4 에서 운영 코드의 PyTorch 추론과 ECR `inference-worker-onnx` 저장소 구분을 없앴다(Worker 는 ONNX 하나, 이미지는 `parking-guardian/inference-worker`).
이 폴더의 도구는 **PyTorch↔ONNX 비교 시점(두 방식, 두 저장소)** 을 전제로 만들었다. `bench_inference.py`·`e2e_bench.py` 의 `yolo` 모드와
`e2e_bench.py` 가드의 저장소 이름 검사는 새 코드에서 동작하지 않는다. 같은 비교를 재현하려면 `git checkout pre-r6-4-pytorch` 를 쓴다.
`node_tests.py`(init 메모리 시험)·`load_test.py`(큐 사전 적재 부하 시험)·`run_in_pod.py` 의 ONNX 쪽 측정은 그대로 쓸 수 있다.
