<img src="docs/visual/banner.svg" width="100%" alt="三维无线网络覆盖仿真与基站部署优化" />

<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <a href="benchmark.py">复现实验</a> &nbsp;·&nbsp; <a href="docs/v1.1/user-guide.md">使用指南</a> &nbsp;·&nbsp; <a href="docs/v1.1/model-spec.md">传播模型</a> &nbsp;·&nbsp; <a href="LICENSE">MIT</a> &nbsp;·&nbsp; <a href="https://github.com/ihffu3">祝宇畅</a></p>

<h1 align="center">三维无线网络覆盖仿真与基站部署优化</h1>

<p align="center">合成校园覆盖率 <strong>45.12% → 79.17%</strong><br>最多部署 3 站，评估 120 次，联合选择站址与发射功率。</p>

下图取自同一合成校园的两次仿真。青色表示达标，灰蓝色表示未达标，深色为建筑掩膜，黄色圆点为基站。

<img src="docs/campus.svg" width="100%" alt="校园的初始与优化覆盖图，青色表示覆盖达标。" />

## 三组对照实验

每个场景从 3 个初始站出发，在 12 个候选位置中最多选 3 个站，并调整功率。对比时固定传播模型、建筑掩膜与 1.5 m 接收高度。接收功率至少为 −95 dBm 且 SINR 至少为 5 dB 的网格计入覆盖面积，分母为有效室外面积。

| 合成场景 | 网格间距 | 初始覆盖率 | 优化后覆盖率 |
| --- | ---: | ---: | ---: |
| 校园 | 5 m | 45.12% | 79.17% |
| 办公园区 | 2.5 m | 52.29% | 84.60% |
| 工业园区 | 2.5 m | 48.81% | 80.57% |

基准实验使用默认搜索策略，种子为 61，单场景限时 30 秒。三次均在完成 120 次评估时停止，均未达到 95% 的目标。运行较慢时可能先触发限时。以上数据仅反映合成场景的仿真结果，现场精度和全局最优性尚未验证。

在独立的 Python 3.13 环境中运行以下命令。脚本会逐项核对表中数值，并可重新生成上方覆盖图。

```sh
python -m pip install -r backend/requirements.lock
python benchmark.py
python scripts/coverage_map.py
python -m pytest -q
```

## 启动本地工作台

安装 Node.js 24 后，在仓库根目录执行以下命令。Windows 也可先运行一次 `初始化.cmd`，之后使用 `启动.cmd` 和 `停止.cmd`。

```sh
cd frontend
npm ci
npm test
npm run build
cd ..
python scripts/run_server.py 8765
```

打开[本地工作台](http://127.0.0.1:8765)，载入校园示例，先仿真初始布局，再运行优化。可切换接收高度、检查弱覆盖区域，或从实验记录载入原始快照。

- [仿真引擎](backend/engine.py)和[评估缓存](backend/evaluation.py)处理传播损耗、天线增益、建筑遮挡、同频干扰和覆盖面积统计。
- [站址优化](backend/optimizer.py)支持默认搜索和多起点搜索，按统一评估预算比较方案。
- 前端以 React、TypeScript 和 Three.js 实现场景编辑。FastAPI 提供计算接口，[存储模块](backend/storage.py)以 SQLite 和文件记录实验输入与结果。

原创代码采用 [MIT 许可证](LICENSE)，依赖项许可见[第三方清单](docs/third-party-licenses.md)。
