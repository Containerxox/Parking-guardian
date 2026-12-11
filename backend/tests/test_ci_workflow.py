"""The image build workflow (.github/workflows/build-push.yml): three images, backend (the `api` target, also used by the
Relay), frontend and the Phase 2 Worker (the `worker` target, repository parking-guardian/inference-worker).

Static checks on the file only (no YAML package needed). The workflow itself runs on GitHub, and it must not be pushed
before the ECR repository `parking-guardian/inference-worker` exists (infra data stack applied), otherwise the worker job
fails and `update-config`, which needs every build job, never runs.
"""
import re
from pathlib import Path

WORKFLOW = (Path(__file__).resolve().parent.parent.parent / ".github" / "workflows" / "build-push.yml").read_text(encoding="utf-8")


def matrix_entries():
    """{component: its lines} from the `include:` list of the build matrix."""
    block = WORKFLOW.split("matrix:", 1)[1].split("steps:", 1)[0]
    entries = {}
    for part in re.split(r"^\s+- component:", block, flags=re.MULTILINE)[1:]:
        name = part.split("\n", 1)[0].strip()
        entries[name] = part
    return entries


def test_three_images_are_built():
    assert set(matrix_entries()) == {"backend", "frontend", "inference-worker"}


def test_backend_is_built_from_the_api_target():
    """A plain `docker build` makes the last stage; the API image is chosen explicitly as the `api` target."""
    assert re.search(r"target:\s*api\b", matrix_entries()["backend"])
    assert "target: ${{ matrix.target }}" in WORKFLOW  # handed to docker/build-push-action


def test_the_worker_is_built_from_the_worker_target():
    """The Phase 2 worker runs the models in-process AND talks to the database, S3 and SQS: that is the `inference-worker` stage
    (API dependencies + onnxruntime + OpenCV, ONNX only since R6-4). `api` has none of it."""
    assert re.search(r"target:\s*inference-worker\b", matrix_entries()["inference-worker"])
    dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM base AS inference-worker\s*$", dockerfile, flags=re.MULTILINE)
    assert "requirements.txt" in dockerfile.split("AS inference-worker", 1)[1].split("AS api", 1)[0]   # sqlalchemy, boto3 ...


def test_no_workflow_step_fetches_pytorch_or_the_yolov5_source():
    """R6-4: the Worker image is ONNX only, so neither the YOLOv5 checkout, the extra build context nor the big-disk cleanup remain."""
    for forbidden in ("yolov5", "YOLOV5", "ultralytics", "build-contexts", "Free disk space", "matrix.yolov5"):
        code = "\n".join(line for line in WORKFLOW.splitlines() if not line.lstrip().startswith("#"))
        assert forbidden not in code, forbidden


def test_the_experimental_onnx_repository_is_not_used():
    """The ONNX Worker image goes to parking-guardian/inference-worker; the R6 trial repository inference-worker-onnx is not a build target."""
    assert "inference-worker-onnx" not in WORKFLOW


def test_images_go_to_the_repository_named_after_the_component():
    assert 'repository=parking-guardian/${{ matrix.component }}' in WORKFLOW


def test_the_config_repo_tags_are_updated_for_all_three_images():
    loop = re.search(r"for image in \(([^)]*)\)", WORKFLOW).group(1)
    assert set(re.findall(r'"parking-guardian/([\w-]+)"', loop)) == {"backend", "frontend", "inference-worker"}
    assert "needs: build" in WORKFLOW  # one tag commit only when every image is in ECR


def test_the_tag_edit_still_fails_loudly_when_an_image_entry_is_missing():
    assert "if n != 1:" in WORKFLOW
    assert "sys.exit" in WORKFLOW


def test_paths_that_trigger_a_build_cover_the_backend_and_the_frontend():
    assert '"backend/**"' in WORKFLOW and '"frontend/**"' in WORKFLOW  # the Dockerfile is under backend/


# --- build context (added after an early CI run failed: `path "./inference" not found`) ----------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
EXPECTED_CONTEXT = {"backend": "./backend", "frontend": "./frontend",
                    "inference-worker": "./backend"}  # backend and worker are built from backend/ (two targets of one Dockerfile)


def declared_context(entry_text):
    match = re.search(r"^\s+context:\s*(\S+)", entry_text, flags=re.MULTILINE)
    return match.group(1) if match else None


def test_every_component_declares_its_own_build_context():
    entries = matrix_entries()
    assert {name: declared_context(text) for name, text in entries.items()} == EXPECTED_CONTEXT


def test_the_context_is_declared_per_entry_not_derived_from_the_component_name():
    """The context used to be `./${{ matrix.component }}`, which made a component whose folder has another name (the
    worker is built from ./backend) look for ./inference-worker."""
    assert "context: ./${{ matrix.component }}" not in WORKFLOW
    assert re.search(r"^\s+context:\s*\$\{\{ matrix\.context \}\}\s*$", WORKFLOW, flags=re.MULTILINE)


def test_every_declared_context_is_a_real_directory_with_a_dockerfile():
    for name, text in matrix_entries().items():
        context = declared_context(text)
        assert context is not None, name
        folder = REPO_ROOT / context
        assert folder.is_dir(), f"{name}: build context {context} does not exist in the repository"
        assert (folder / "Dockerfile").is_file(), f"{name}: no Dockerfile in {context}"


# --- Phase 2: the worker image reaches the config repo and ECR (P1, P2) ---------------------------------------------------

CONFIG_REPO = REPO_ROOT.parent / "parking-guardian-config"
INFRA_REPO = REPO_ROOT.parent / "parking-guardian-infra"


def test_the_commit_message_names_every_image():
    assert "backend·frontend·inference-worker" in WORKFLOW


def tag_edit_code():
    """The Python program the workflow runs in the config checkout (the heredoc between <<'PY' and PY), un-indented."""
    import textwrap
    body = WORKFLOW.split("<<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    return textwrap.dedent(body)


def test_the_tag_edit_program_rewrites_the_three_images(tmp_path):
    """Run the workflow's own tag-editing code against a copy of the real kustomization.yaml."""
    import subprocess
    import sys
    source = CONFIG_REPO / "apps" / "parking-guardian" / "overlays" / "dev" / "env" / "kustomization.yaml"
    if not source.exists():
        import pytest
        pytest.skip("config repo not next to this repository")
    (tmp_path / "kustomization.yaml").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-I", "-c", tag_edit_code(), "abc1234"], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr
    text = (tmp_path / "kustomization.yaml").read_text(encoding="utf-8")
    pairs = dict(re.findall(r"- name: parking-guardian/([\w-]+)\n\s+newTag: (\S+)", text))
    # quoted: numeric hashes break kustomize.
    assert all(pairs[name] == '"abc1234"' for name in ("backend", "frontend", "inference-worker"))


def test_the_tag_edit_program_fails_when_the_worker_entry_is_missing(tmp_path):
    """A kustomization.yaml without the worker entry must stop the job instead of silently skipping the worker."""
    import subprocess
    import sys
    source = CONFIG_REPO / "apps" / "parking-guardian" / "overlays" / "dev" / "env" / "kustomization.yaml"
    if not source.exists():
        import pytest
        pytest.skip("config repo not next to this repository")
    text = re.sub(r"  - name: parking-guardian/inference-worker\n\s+newTag: \S+\n", "", source.read_text(encoding="utf-8"))
    (tmp_path / "kustomization.yaml").write_text(text, encoding="utf-8")
    done = subprocess.run([sys.executable, "-X", "utf8", "-I", "-c", tag_edit_code(), "abc1234"], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode != 0 and "parking-guardian/inference-worker" in done.stderr + done.stdout


def test_the_worker_repository_exists_in_the_infra_code():
    shared = INFRA_REPO / "terraform" / "shared"
    if not shared.exists():
        import pytest
        pytest.skip("infra repo not next to this repository")
    # The real list lives in the git-ignored terraform.tfvars; the committed example and the variable description name the three images.
    example = (shared / "terraform.tfvars.example").read_text(encoding="utf-8")
    assert "inference-worker" in example
    cicd = (shared / "github_oidc.tf").read_text(encoding="utf-8")
    assert "resources = [for r in aws_ecr_repository.this : r.arn]" in cicd   # the push permission follows the repository list
