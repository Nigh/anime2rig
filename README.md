# anime2rig

把设定图交给能读图和执行命令的 Codex、OMP 或 Pi。可以直接说“按 AGENTS.md 从这张图制作角色，项目名 hana”。没有自动发现仓库说明的客户端，在首条消息指定读取 AGENTS.md。Agent 负责标注、拆层、准备生图包和返修。用户只需在需要时使用外部 ChatGPT Image 2.6 并保存结果。

[架构与上游依据](DESIGN.md) · [Agent 接管步骤](skills/anime2rig/SKILL.md)

## 本地执行

使用 Python 3.10+、Pillow、NumPy 和 ImageMagick 7 的 magick 命令。实测环境为 Linux、Python 3.14、Pillow 12.1、NumPy 2.3、ImageMagick 7.1.2。依赖缺失时在本地虚拟环境中安装 requirements.txt。所有命令从本目录执行。

```sh
python3 -m unittest -v
python3 rig.py init hana /path/to/character.png
# Agent 根据 source.png 填好 workspace/hana/plan.json
python3 rig.py build hana
python3 rig.py watch hana
```

init 不覆盖同名目录。build 立即处理已有文件并输出状态，缺差分时仍可检查基础层。watch 每秒检查文件修改，结果齐全后退出，检查 status.json 的 ready 和 errors。关闭进程后没有后台监控，重开 watch 或 build 会收取离线期间的结果。一个项目只运行一个写入进程。若遇到部分写入，完成保存后监听器会再次读取。建议先另存临时文件再改名。

## 用户如何交图

按 Agent 给出的 workspace/hana/tasks/任务名-哈希/ 路径逐项处理。把 reference.png、guide.png 和 mask.png 附给外部 ChatGPT，粘贴 prompt.txt 全文。依据 acceptance.txt 检查，将下载的透明 PNG 保存为同一目录下的 **result.png**。不要给结果加标记或预合成背景。旧任务保留供回查，当前以 status.json 的 waiting 为准。支持中途停下逐项交付。

## Agent 的计划文件

init 生成待标注的 JSON，空轮廓会报错。计划使用左上原点，x 向右、y 向下。crop 为原图 [左,上,右,下]，右下不含；pad 为裁后四边扩展 [左,上,右,下]。其余坐标均在最终画布上。先给水平向右的手臂留空间。默认保留原透明度，不透明图从左上角相连的近色背景开始清除，tolerance 默认 12，并对单像素混色边缘估算去底色。复杂背景、封闭孔洞或触边角色应提供 matte。使用 matte 时跳过自动去底，按扩边后的尺寸准备蒙版。

- order 从后到前，parts 与之一一对应。默认后发、左右腿、躯干、左右臂、脸、左右眉眼、中性嘴、左右侧发、刘海、发饰。画面左右用 L/R。可调整顺序，去掉原图不存在的可选图层。face、neutral 和动作臂必需。arm 默认 arm_R。
- 每层 mask 接受多边形数组或项目根下的灰度 PNG 文件名，白色保留。可见区以 128 为界，重叠像素归前层。matte、fill、差分 mask 也适用这一文件或多边形格式。mask 示例为 `[[[10,20],[35,20],[35,46],[10,46]]]`。可用全画布灰度图精修细节。
- anchor 是绝对坐标 [x,y]。动作臂肩关节与 neutral 嘴中心必须提供，其余默认包围盒上边中点。parent 可指定父层 ID 或 null。可选 fill 给出需要露出的完整补片范围，自动与前层遮挡区求交。prompt 补充局部绘制要求。没有 fill 就不会请求该补片。
- states 的 A、I、U、O 分别与原嘴组成五种嘴形。point、think、surprise、warn 为替代动作臂的完整局部图，置于前景。每项填写 mask 和可选 prompt。mask 应紧贴目标外接框，允许内部透明。指向图以肩为轴，0° 向右，顺时针。animation 可调 breath 像素、hair 角度、period 秒，默认 4、3、4。
- 返回图宽高比允许 1.5% 偏差，自动缩放回原画布，按 alpha 框中心平移，对目标蒙版裁切。主体尺寸偏差和裁切损失过大会拒收。不会自动矫正透视、旋转或错误手势。自然轮廓、关节位置、色彩连续性需 Agent 目检。

## 返修、验收与输出

- 修改 plan、源图或蒙版后重新 build。任务按参考图、提示与目标蒙版寻址。替换单层时将同画布 RGBA 放入 replace/层ID.png，覆盖整个该层，移走即可恢复。差分覆盖要求对应任务已有合格输入。直接修改 out 会被重建。输入仍会重新检查，未变 PNG 与 PSD 复用。变更可见原像素会产生 changed，须复核。
- 用 `python3 rig.py retry hana 完整任务目录名` 归档原 result 并重开任务。仅在结果存在时使用。提示需改变时编辑计划再 build。保留源图、计划、蒙版、tasks、replace 和 handoff.json 即可重建。
- status.json 包含待办、错误、配准偏移、未归属和重组变化像素数。unassigned.png 白色为漏分。检查空层、重复差分、父级环、PSD 回读。ready 只表示结构检查通过。失败时先读 status，旧输出可能过期。
- out/character.psd 为 8 位 RGBA 分层文件，差分默认隐藏。独立层 PNG 全画布对齐，merged.png 为中性重组。rig.json 含画布、图层 ID、PSD 名、PNG 路径、box 左上右下、z、绝对锚点、父级、组、状态、初始可见性、动画参数与 QA。蒙版已应用至 alpha。双击 out/index.html 离线检查，保留同目录 rig.js 和 PNG，更新后刷新。预览采用刚性分层变换，精细网格与录像用下述上游运行时。

## 可选上游

仅在需要时安装。先审查代码、许可证与依赖，记录 `git rev-parse HEAD` 到项目交接文件。仓库放在 workspace/upstream 下，避免模型、临时结果与生产代码混杂。

```sh
mkdir -p workspace/upstream
gh repo clone 852wa/Anime2.5DRig workspace/upstream/Anime2.5DRig
python3 rig.py runtime hana
```

访问 http://127.0.0.1:8001/ 拖入 character.psd 调试，或访问 http://127.0.0.1:8001/?obs=1&model=character.psd 自动加载。仅本机静态服务，未开启 OBS 双向同步。也可用 Still2Rig 的 Runtime WebUI 比较动作。

```sh
gh repo clone shinshin86/still2rig-psd workspace/upstream/still2rig-psd
(cd workspace/upstream/still2rig-psd && npm install && npm run preview)
```

打开打印地址并拖入 PSD。上述两个运行时依靠图层名推断，可能不识别独立眉眼、完整眼球、额外动作和自定义口型。核对可见性，使用本地预览检查完整状态集。

### See-through

```sh
gh repo clone shitagaki-lab/see-through workspace/upstream/see-through
# 按该版本 README 安装匹配显卡的推理环境，权重放在 workspace 内
SEE_PYTHON="$PWD/workspace/see-env/bin/python" python3 rig.py see hana
# 用实际输出文件路径替换下行变量
python3 rig.py import hana "$PSD_PATH"
```

see 在上游目录执行官方脚本，将 HF_HOME、TORCH_HOME 和 XDG_CACHE_HOME 指向 workspace 内。默认结果在 workspace/upstream/see-through/workspace/layerdiff_output/，同名输出应先备份。import 也可接收用户已放入 workspace 的本地 PSD，打印序号和层名并将 alpha 放至 see-序号.png。若有组、裁边或不同画幅，检查位置与实际内容再引用。模型结果仅作蒙版参考。无需上传至 Space 或 Colab。

### 外部 API 文件桥

只在明确启用时执行 `RIG_API=https://你的服务地址 python3 rig.py api hana`。可选环境变量 RIG_TOKEN 用作 Bearer。按顺序对每个缺结果的任务 POST JSON，prompt 为文本，reference、mask、guide 为原始 PNG 的标准 Base64 字符串。服务应返回 PNG 二进制。此约定需要匹配的服务端，不能直接填任意厂商地址。会把参考图发送到指定服务并可能计费。超时或错误即停，不自动重复扣费。已落盘结果保留。build 和 watch 永不请求 API。
