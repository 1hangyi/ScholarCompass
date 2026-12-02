"""Offline Transformers backend; loads existing weights without modifying them."""
import importlib.metadata
import time


class TransformersBackend:
    def __init__(self, model_path, gpu_budget_gib=15):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is required for this smoke test")
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(gpu_budget_gib * 1024**3 / total, 1), 0)
        torch.manual_seed(42)
        self.torch = torch
        started = time.monotonic()
        self.tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_path, local_files_only=True, device_map={"": 0},
            dtype=torch.bfloat16, attn_implementation="sdpa",
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16),
        ).eval()
        torch.cuda.synchronize()
        self.metadata = {
            "backend": "transformers", "model_path": model_path,
            "quantization": "bitsandbytes NF4 double quantization",
            "compute_dtype": "bfloat16", "thinking": False, "seed": 42,
            "gpu_budget_gib": gpu_budget_gib, "load_seconds": time.monotonic() - started,
            "versions": {name: importlib.metadata.version(name) for name in
                         ("torch", "transformers", "accelerate", "bitsandbytes")},
        }

    def __call__(self, messages, args):
        text = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        inputs = self.tokenizer(text, return_tensors="pt", add_special_tokens=False).to("cuda:0")
        if inputs.input_ids.shape[-1] + args.max_tokens > 8192:
            raise ValueError("Smoke-test context budget is 8192 tokens; shorten materials")
        start = time.monotonic()
        with self.torch.inference_mode():
            output = self.model.generate(
                **inputs, max_new_tokens=args.max_tokens, do_sample=False,
                max_time=args.timeout, pad_token_id=self.tokenizer.eos_token_id)
        self.torch.cuda.synchronize()
        generated = output[0, inputs.input_ids.shape[-1]:]
        return self.tokenizer.decode(generated, skip_special_tokens=True), {
            "prompt_tokens": inputs.input_ids.shape[-1], "completion_tokens": len(generated),
            "seconds": time.monotonic() - start,
            "peak_allocated_bytes": self.torch.cuda.max_memory_allocated(),
            "peak_reserved_bytes": self.torch.cuda.max_memory_reserved(),
            "ended_with_eos": int(generated[-1]) == self.tokenizer.eos_token_id if len(generated) else False,
        }
