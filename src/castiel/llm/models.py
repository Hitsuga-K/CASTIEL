"""Model catalog. Source revisions and LFS SHA-256 come from Hugging Face APIs.

No model is implicitly downloaded. Only exact, pinned GGUF files are offered.
"""
from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class ModelArtifact:
    filename: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ModelOption:
    id: str
    name: str
    description: str
    hf_repo: str | None = None  # upstream repository name (not a llama.cpp argument)
    revision: str = ""
    artifacts: tuple[ModelArtifact, ...] = ()
    ram_gib: int = 4

    @property
    def size_bytes(self) -> int:
        return sum(file.size for file in self.artifacts)

    @property
    def available(self) -> bool:
        return bool(self.hf_repo and self.revision and self.artifacts)

    def download_url(self, file: ModelArtifact) -> str:
        if not self.available or file not in self.artifacts:
            raise ValueError("Файл не указан в проверенном каталоге.")
        return (f"https://huggingface.co/{self.hf_repo}/resolve/{self.revision}/"
                f"{quote(file.filename, safe='')}")


DEFAULT_MODEL_ID = "qwen3-0.6b"


def _file(filename, size, sha):
    return ModelArtifact(filename, size, sha)


def _qwen3(size, quant, revision, count, sha, ram, description):
    name = f"Qwen3-{size}"
    return ModelOption(
        f"qwen3-{size.lower()}", f"Qwen3 {size} · {quant}", description,
        f"Qwen/{name}-GGUF", revision, (_file(f"{name}-{quant}.gguf", count, sha),), ram,
    )


def _qwen4(quant, suffix, ram, description, parts):
    return ModelOption(
        f"qwen4-35b-a3b{suffix}", f"Qwen4 35B-A3B · {quant}", description,
        "ggml-org/Qwen4-35B-A3B-GGUF", "3491e7cd686ae33d406931faf76db98fc6cb9c06",
        tuple(_file(f"Qwen4-35B-A3B-{quant}-{index:05d}-of-00003.gguf", size, sha)
              for index, (size, sha) in enumerate(parts, 1)), ram,
    )


MODEL_OPTIONS = (
    ModelOption(DEFAULT_MODEL_ID, "Qwen3 0.6B · Q4_K_M",
                "Стартовая модель для слабых ПК.", "bartowski/Qwen_Qwen3-0.6B-GGUF",
                "f9184d8b4c371cb52af5b8cb3d38e55e3cf0f4a0",
                (_file("Qwen_Qwen3-0.6B-Q4_K_M.gguf", 484220320,
                       "9acfc1e001311f34b4252001b626f2e466d592a42065f66571bff3790d4e1b14"),), 4),
    _qwen3("1.7B", "Q8_0", "90862c4b9d2787eaed51d12237eafdfe7c5f6077", 1834426016,
           "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a", 6,
           "Более крупная модель с 8-битными весами."),
    _qwen3("4B", "Q4_K_M", "bc640142c66e1fdd12af0bd68f40445458f3869b", 2497280256,
           "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5", 8,
           "Сбалансированная модель; на слабом CPU может быть медленной."),
    _qwen3("8B", "Q4_K_M", "7c41481f57cb95916b40956ab2f0b139b296d974", 5027783488,
           "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785", 12,
           "Крупная модель; требуется больше оперативной памяти."),
    _qwen3("14B", "Q4_K_M", "530227a7d994db8eca5ab5ced2fb692b614357fd", 9001752960,
           "500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0", 16,
           "Требовательная модель; не рекомендуется для 12 ГБ RAM."),
    _qwen3("32B", "Q4_K_M", "938a7432affaec9157f883a87164e2646ae17555", 19762149024,
           "efd971561896866f0e910cce52761ca77b1b138090c7f15fe284676d57d1f689", 32,
           "Очень крупная модель."),
    _qwen4("Q2_K", "-q2-k", 40, "Три части GGUF. ВНИМАНИЕ: совместимость с поставляемой llama.cpp не подтверждена; запуск может не удаться.", (
        (10948256, "6461af7b5ba3b888925e85cfbd15834705e30e69234c528963170b1ee051efd1"),
        (23459811904, "71b83f6501e5356adffa7ae5c4dbb485018e2c47b9c1784b44d903cc31af174f"),
        (4393913760, "92caba995e51efe9f9ccca4752f14d4cf753d893e7ed57d5d171483f66a86f8f"),
    )),
    _qwen4("Q4_K_M", "", 48, "Три части GGUF. ВНИМАНИЕ: совместимость с поставляемой llama.cpp не подтверждена; запуск может не удаться.", (
        (10948032, "3541f3a49fa532033534566924d059f408365636fb0bb7e43743e3a1868e972c"),
        (27989660224, "5adee87dac6970b651dae0221d822f8ffbe99f3dbd49b9f654c750ae091a0634"),
        (4897230240, "70d8ede707bb6c36bdd91c3d728b76378e61a991177cdcc7b65bee70dde5f5e7"),
    )),
    _qwen4("Q8_0", "-q8-0", 64, "Три части GGUF. ВНИМАНИЕ: совместимость с поставляемой llama.cpp не подтверждена; запуск может не удаться.", (
        (10948032, "b03df4acf9c15005f646f0fe5800e08f6612d8e91542037c5efec740752afe97"),
        (42619392576, "3c4409015f3c39342f41797094ba5d0789c4001c8cf5ad0162292f9737146ff7"),
        (6373625248, "1711040e2f336c3772a028c25efd184327278ee07461ae4f2e913da883f15a8d"),
    )),
)

_MODELS_BY_ID = {model.id: model for model in MODEL_OPTIONS}


def get_model_option(model_id: str) -> ModelOption:
    try:
        return _MODELS_BY_ID[model_id]
    except KeyError as exc:
        raise ValueError(f"Неизвестная модель CASTIEL: {model_id}") from exc
