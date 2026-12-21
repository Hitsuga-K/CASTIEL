from dataclasses import dataclass


@dataclass(frozen=True)
class ModelOption:
    id: str
    name: str
    description: str
    hf_repo: str | None = None


DEFAULT_MODEL_ID = "qwen3-0.6b"

MODEL_OPTIONS = (
    ModelOption(
        id=DEFAULT_MODEL_ID,
        name="Qwen3 0.6B · Q4_K_M",
        description="Уже установлен локально, около 0,48 ГБ.",
    ),
    ModelOption(
        id="qwen3-1.7b",
        name="Qwen3 1.7B · Q8_0",
        description="Скачается при первом запросе. Более точный, но тяжелее варианта 0.6B.",
        hf_repo="Qwen/Qwen3-1.7B-GGUF:Q8_0",
    ),
    ModelOption(
        id="qwen3-4b",
        name="Qwen3 4B · Q4_K_M",
        description="Скачается при первом запросе, размер около 2,5 ГБ.",
        hf_repo="Qwen/Qwen3-4B-GGUF:Q4_K_M",
    ),
    ModelOption(
        id="qwen3-8b",
        name="Qwen3 8B · Q4_K_M",
        description="Скачается при первом запросе, размер около 5 ГБ.",
        hf_repo="Qwen/Qwen3-8B-GGUF:Q4_K_M",
    ),
    ModelOption(
        id="qwen3-14b",
        name="Qwen3 14B · Q4_K_M",
        description="Скачается при первом запросе, размер около 9 ГБ.",
        hf_repo="Qwen/Qwen3-14B-GGUF:Q4_K_M",
    ),
    ModelOption(
        id="qwen3-32b",
        name="Qwen3 32B · Q4_K_M",
        description="Скачается при первом запросе, размер около 19,8 ГБ.",
        hf_repo="Qwen/Qwen3-32B-GGUF:Q4_K_M",
    ),
    ModelOption(
        id="qwen4-35b-a3b-q2-k",
        name="Qwen4 35B-A3B · Q2_K",
        description=(
            "Скачается при первом запросе, размер около 27,9 ГБ. "
            "Самый компактный вариант Qwen4; всё равно требует много памяти."
        ),
        hf_repo="ggml-org/Qwen4-35B-A3B-GGUF:Q2_K",
    ),
    ModelOption(
        id="qwen4-35b-a3b",
        name="Qwen4 35B-A3B · Q4_K_M",
        description=(
            "Скачается при первом запросе, размер около 32,9 ГБ. "
            "Нужен большой запас оперативной памяти."
        ),
        hf_repo="ggml-org/Qwen4-35B-A3B-GGUF:Q4_K_M",
    ),
    ModelOption(
        id="qwen4-35b-a3b-q8-0",
        name="Qwen4 35B-A3B · Q8_0",
        description=(
            "Скачается при первом запросе, размер около 49 ГБ. "
            "Более крупная квантовка для систем с большим запасом памяти."
        ),
        hf_repo="ggml-org/Qwen4-35B-A3B-GGUF:Q8_0",
    ),
)

_MODELS_BY_ID = {model.id: model for model in MODEL_OPTIONS}


def get_model_option(model_id: str) -> ModelOption:
    try:
        return _MODELS_BY_ID[model_id]
    except KeyError as exc:
        raise ValueError(f"Неизвестная модель CASTIEL: {model_id}") from exc
