# 模型评估与边界

所有模型通过公开库加载；普通文本清洗不会导入Torch。默认local_files_only=true，模型必须由用户显式下载。权重和模型缓存不提交Git。建议固定model_revision为提交SHA，并在自己的数据版本记录中保存模型文件SHA；不要把移动的main当作长期不变的模型版本。

PPL入口为`models.PerplexityScorer.score`。逐文本编码，不截掉长尾；滑窗保留左侧上下文，新窗口只对前一窗口未评分的目标计NLL。第一token没有前序上下文，不计入分母。右padding的label设为-100，并同时使用目标及前序attention mask，不能仅按padding token ID排除（EOS可能也作为pad）。总NLL除以全部有效目标token数后再exp，不能直接平均窗口PPL。空文本/单token返回None与明确reason；配置max_ppl时此类样本过滤。窗口受模型context限制；stride必须小于window。

数值测试用非均匀可预测logits，对长短混合batch、真实token等于pad、N−1计数和单条/批量一致性逐项断言。公开权重CPU smoke使用：

| 模型 | 固定revision | 用途 |
|---|---|---|
| hf-internal-testing/tiny-random-GPT2LMHeadModel | af80da83ccf23171bfb7624542c8555a20e5951d | 加载、真实forward、mask/窗口/批次一致性 |
| hf-internal-testing/tiny-random-CLIPModel | 703b075aa101387f504f075dca2e0c78c99ee420 | 图文forward、归一化余弦与缓存 |
| sentence-transformers/all-MiniLM-L6-v2 | 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 | 120条语义去重benchmark |

前两个模型是公开的**随机测试权重**，不是可用于实际质量筛选的校准模型。一次较旧tiny-random-clip fixture的processor尺寸224与模型尺寸30不一致，真实测试失败后改用配套一致的tiny-random-CLIPModel；未通过修改分数或删除测试掩盖失败。模型卡/许可仍需使用方核对，缓存不再分发。

显式准备smoke模型（约数MB，脚本限制10MB；普通pytest不会自动下载）：

```powershell
python -m pip install -e ".[models]"
python scripts/download_smoke_models.py --destination models/smoke
$env:PIPELINE_TEST_GPT2=(Resolve-Path models/smoke/tiny-random-GPT2LMHeadModel)
$env:PIPELINE_TEST_CLIP=(Resolve-Path models/smoke/tiny-random-CLIPModel)
python -m pytest tests/test_models.py -q
```

CLIP以公开Transformers CLIP模型分别提取图像与文本特征，L2归一化后取点积；它不是softmax概率，不能把0.3解释为30%正确。特征缓存以模型名称/revision及资源内容/文本摘要为键，SQLite持久化，内存缓存限1024项。使用本地目录时修改权重必须变更revision/输出目录，避免旧缓存复用。低于min_clip的图文对隔离，进入review；配对资源丢失或损坏同样隔离。默认只对image_text Schema评分。

PPL受语言模型语料、分词器、语言与领域影响：常见模板/重复文本可能低PPL；正确代码、数学、专业术语或模型不熟悉的中文可能高PPL。不同tokenizer模型的PPL不直接可比。CLIP通常受英文训练分布、领域、图片细节、OCR和文本截断影响，无法证明事实正确或安全。Embedding相似度可能忽略数字、否定词、实体和动作差异，必须人工审查误删。

语义去重目前使用小规模精确余弦搜索：每个代表存一个归一化向量，查询O(Nd)，整体最坏O(N²d)，不是可直接覆盖亿条的向量系统。公开MiniLM在此合成语料上的真实误删/漏删保留在benchmark记录，不能外推真实语义质量。

ClassifierScorer以label2id指定类别的softmax分数作可选阈值，文本截断长度遵循tokenizer。接口和过滤Hook有Mock验证，未宣称随机或任意公开分类器具有数据质量分类能力。CPU已验证；本机Torch为CPU构建，GPU路径没有运行。

DeepSeek默认禁用付费；Qwen默认local_files_only，不下载大型模型。视觉任务只允许adapter.vision=true；本地Qwen VLM使用AutoProcessor和AutoModelForImageTextToText。当前未部署Qwen/VLM、未使用API密钥、未调用付费端点。Mock不代表真实模型能力；其输出带_synthesis.mock=true。

设计参考：[Transformers PPL说明](https://huggingface.co/docs/transformers/perplexity)、[CLIP文档](https://huggingface.co/docs/transformers/model_doc/clip)、[datasketch LSH文档](https://ekzhu.com/datasketch/lsh.html)。LSH文档明确召回不是精确穷举，阈值与num_perm影响误召回和漏召回。
