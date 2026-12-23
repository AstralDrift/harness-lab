# Models

One model at a time. The active benchmark is Glimmer. Qwen4 is the second set of a comparison between harnesses, because the public board has a column for it ([README](README.md), "The same on Qwen4").

## Glimmer

Muse Glimmer 1.5 30B INT4 Q4_K, revision 916bf4e6737f6e99751310a7d4c569f21da516aa. Use the [installed recipe](prompts/01-serve.md) with DFlash2, one slot, 524288 tokens and xhigh reasoning. Keep the same deployment for controls and candidates. The gateway advertises the trained context. Verify the actual slot via the engine log and the proxy.

Qwen Code in historical results is a harness that ran on Glimmer.
