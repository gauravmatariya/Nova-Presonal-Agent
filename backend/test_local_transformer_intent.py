import importlib.util
from pathlib import Path
import pytest
from modules.nova_multitask_engine import decompose_multi_goal


def test_local_transformer_separates_spoken_tasks_without_new_action_arguments():
    from modules.intelligence.task_domain import infer_domain
    if not (Path(__file__).resolve().parents[1] / 'models/clip-vit-base-patch32/text_model_quantized.onnx').is_file():
        pytest.skip('Optional transformer weights not installed')
    pytest.importorskip('onnxruntime')
    pytest.importorskip('tokenizers')
    assert infer_domain('Firefox launch karo') == 'APP'
    assert infer_domain('sales record sort karo') == 'DATA'
    assert infer_domain('mere saath baat karo') == 'GENERAL'
    request = 'Firefox launch karo aur sales record sort karo'
    assert decompose_multi_goal(request) == ['Firefox launch karo', 'sales record sort karo']
    blocked = 'Firefox launch mat karo aur sales record sort karo'
    assert decompose_multi_goal(blocked) == [blocked]


def test_local_transformer_missing_keeps_existing_general_route(monkeypatch):
    from modules.intelligence import task_domain
    def unavailable():
        raise FileNotFoundError('Optional model not installed')
    monkeypatch.setattr(task_domain, '_prototypes', unavailable)
    assert task_domain.infer_domain('Firefox launch karo') == 'GENERAL'
