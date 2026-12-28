# 环境与运行方法

从仓库根目录运行命令。采集、训练与推理使用独立的 Python 环境。只有评测复算可直接使用仓库内的实验数据完整执行。

## 文献采集

```bash
cd collection
python -m pip install -r requirements.txt
python -m pytest -q tests
```

按需运行 `python -m collector.pipeline --target 5` 试采集，随后用 `python -m collector.review --port 8765` 打开本地审核界面。采集会联网，向本地 data 目录写入文件。使用 `python -m collector.export` 导出，随后执行 `python -m scripts.verify_exports` 核对导出结果。按顺序运行写库操作。

此模块为起始采集流程。正式研究还进行了分批补采和筛选，当前在线检索结果与历史库会有差别。

## 模型训练

实验使用 ms-swift 4.6.0、PyTorch 2.8.0、torchvision 0.23.0、Transformers 4.57.6、PEFT 0.17.1、Accelerate 1.10.1 和 qwen-vl-utils 0.0.14。按 GPU 环境安装相应的 PyTorch 发行包，在独立环境中安装训练依赖。

1. 将基模放在 `models/Qwen3-VL-8B-Instruct` 或 `models/Qwen3-VL-2B-Instruct`。
2. 准备 `data/train.jsonl` 和 `data/validation.jsonl`。每条消息内图片占位符与 images 对应，图片路径须能在训练机上解析。系统提示见 [system.txt](inference/system.txt)。
3. 在分配好的 GPU 上执行对应配置。输出保存在 runs 下。保留原始 1,780 条实验的五轮训练与预热参数，更换数据规模时请复核配置。

```json
{"messages":[{"role":"system","content":"系统提示"},{"role":"user","content":"<image>\n【图注】\n图注内容\n\n【论文摘要】\n\n\n【相关正文】\n\n\n【用户问题】\n问题内容"},{"role":"assistant","content":"参考答案"}],"images":["data/images/example.png"]}
```

```bash
python training/train.py training/8b_M6.json
# 或
python training/train.py training/2b_M4.json
```

训练入口检查答案监督区间、可训练模块、梯度累积和适配器重载。实验以验证集监督 token 加权交叉熵最低的轮次选模。8B M6 的 1,780 条版本选中第 3 轮 checkpoint-669。

## 本地推理

原实验服务使用 vLLM 0.11.2、PyTorch 2.9.0、Transformers 4.57.6，另需 FastAPI、Uvicorn、Pillow 和支持 image_patch_size 的 qwen-vl-utils。服务使用 Qwen3-VL-8B-Instruct 和 M6 LoRA 适配器。将基模和适配器分别放在 `inference/model` 和 `inference/adapter`，或设置 VS_MODEL、VS_ADAPTER。

[verified.json](inference/verified.json) 记录原实验 checkpoint-669 两个适配器文件的 SHA-256。自训权重需要先核对兼容性，再更新文件摘要、服务内显示的模型名称与检查点编号。不要沿用原模型身份发布新权重。

服务默认仅监听 127.0.0.1，端口 18210。请在服务进程与客户端的环境中配置同一 VS_API_KEY，保持密钥在仓库之外。先启动服务，再在另一个终端提供自备 PNG 图片。

```bash
python inference/service.py
```

```bash
python inference/sanity.py path/to/figure.png
python inference/vital_client.py path/to/figure.png --question "图中两组的差异如何解释？" --context "队列研究的分组和统计方法"
```

POST `/v1/interpret` 接收图片 Base64、问题和可选的 caption、abstract、context。POST `/v1/chat/completions` 支持一条 user 消息和一张 data URL 图片，可设置 stream。总上下文 16,384 token，最大输出 4,096 token。

## 评测数据

`results/answers.csv` 中每行对应一个模型对一道题的评分。group 为匿名论文编号，condition 为材料条件。I、IC、ICA、ICAC 依次对应仅图、加入图注、再加摘要、再加正文。数值列 I 单独表示证据不足的陈述数。off_task 标记完全偏题。评分摘要中的 lo 和 hi 是按论文分组重采样的区间端点。

`results/splits.csv` 中的训练版本存在包含关系。保留验证和保留测试属于备用材料，未计入主测试。训练曲线数据覆盖 180、980 和 1,780 条实验的 10 组训练配置，详见 train.csv。
