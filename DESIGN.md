# 设计与取舍 · 2026-12-14

本机 gh repo view 四次均无法连接 api.github.com。以下依据公开仓库文件列表、许可证标识与 README，未拉取或执行上游代码。部署时记录实际 commit，更新前重验接口。

|项目|核实范围与接入|
|---|---|
|[still2rig-psd](https://github.com/shinshin86/still2rig-psd) MIT|Node CLI、WebUI 和 npm runtime。支持 See-through、表情请求、arm-import、repair、motion-qa。alpha，单张图不能还原真实闭眼。沿用分离原像素与补绘、哈希失效、独立表情请求与运动复核流程。其命令依赖自身 job 结构，不伪装兼容。|
|[image-to-psd](https://github.com/link-ding/image-to-psd) 根目录未见授权|Python Pillow/NumPy/psd-tools，19 类可编辑蒙版，允许空层。只参考全画布、从后往前、回读检查的流程，不复制代码，不补空层。|
|[See-through](https://github.com/shitagaki-lab/see-through) Apache-2.0 代码|直接调用 inference_psd.py。LayerDiff 3D 与 Marigold 伪深度，头身分阶段，最多 23 类。1280 bf16 上游估算 12–16 GB 显存。权重及基础模型另查授权。按实际 PSD 序号导入 alpha，左右和遮挡由 Agent 复核。|
|[Anime2.5DRig](https://github.com/852wa/Anime2.5DRig) MIT|直接挂载其浏览器运行时，复用自动网格、头发物理、锚点调试和录像。ag-psd MIT，MediaPipe Apache-2.0。依赖 face 命名，完整眼球追踪需要白眼、虹膜等细层。额外用本地预览处理自定义动作和五口型，其设置 JSON 独立。|

[OpenAI 模型表](https://developers.openai.com/api/docs/models)列出 gpt-6.3-astra，图文输入、文本输出，约 1.05M 上下文与 128K 最大输出。用视觉 Agent 直接读原图、写轮廓与关节点、检查叠图，省去强制姿态模型。不假定它能逐像素分割、恢复背面、跨会话监听或直接输出 RGBA。[图像模型列表](https://developers.openai.com/api/docs/models/all)有 GPT-Image-2.6 Sunburst 和 Flare，不能据此判断 ChatGPT 与 Codex 实际路由、质量档或孰优。默认外部手工。比较需相同输入、尺寸、提示、多个样本盲评边界偏移与风格，未实测。

## 数据流

单角色单写者。Agent 从设定图选正视区域，给出可见轮廓或借用模型蒙版、隐藏补片区域和动作锚点。前层优先分配原像素。仅缺失补片与差分进入外部任务，按内容寻址，结果只从文件读取。独立 PNG 是构建缓存，PSD 交给 ImageMagick，附加隐藏状态并回读。发布以 JSON 为入口，结构通过仍需视觉验收。多视图背面不可推断，360° 表示屏幕平面内指向。
