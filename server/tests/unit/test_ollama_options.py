from doll_server.config import Settings
from doll_server.engines.ollama_llm import OllamaLLM


def test_gpu_option_is_only_sent_when_set():
    assert "num_gpu" not in OllamaLLM("m")._options
    assert OllamaLLM("m", num_gpu=0)._options["num_gpu"] == 0


def test_setting_defaults_to_automatic_gpu():
    assert Settings(_env_file=None).llm_num_gpu is None
    assert Settings(llm_num_gpu=0, _env_file=None).llm_num_gpu == 0
