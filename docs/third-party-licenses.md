# 第三方依赖与许可清单

本清单按工作区当前锁文件与已安装包元数据生成，快照日期：2026-10-01。它用于依赖归属与许可来源核对，不替代法律审查、商标/素材审查或正式发布版本重刷。当前Python只有扁平环境锁，没有独立顶层requirements.in；“直接”类别按源码导入推定，其他Python包根据已安装distribution的Requires-Dist关系识别为传递依赖，剩余包明示为待核。

许可标识来自Python已安装distribution的License-Expression/License/Classifier元数据，或npm包`package.json`；未安装的npm平台可选项采用package-lock.json声明并明确标记未安装。原有110份Python/npm正文已逐文件与精确锁定版本的已安装distribution/包文件校验SHA-256。另有两份npm许可正文在已安装包中缺失，现从精确版本的官方仓库tag复制，来源及正文哈希列于下文。未复制第三方源代码；未安装平台包仍未获取其文件。元数据和仓库声明不构成法律意见；发布前需核对许可保留声明、源码提供、NOTICE、商标及再分发条件。

快照（2026-10-01）：Python锁定27个，附51份许可/NOTICE正文；npm lock 99个条目，本机精确安装55个，附59份包内正文，另补2份官方tag正文，共112份文件。44个可选平台包未安装、未复制正文。

## Python：backend/requirements.lock

运行时直接项：FastAPI、NumPy、Pillow、Pydantic、Uvicorn；SciPy按方案架构要求列为运行时数值扩展依赖，但当前业务源码未见直接调用，后续应确认其实际用途并评估是否保留。开发/测试/工具直接项：httpx、pytest、psutil（后者用于性能脚本）。其余依赖分类按当前已安装metadata计算。

| 包 | 精确锁定版本 | 分组 | 许可metadata | 许可正文 |
|---|---:|---|---|---|
| annotated-doc | 0.0.5 | 运行时传递 | MIT | [许可文件目录](../deliverables/licenses/python/annotated-doc-0.0.5/)（1份） |
| annotated-types | 0.8.0 | 运行时传递 | MIT | [许可文件目录](../deliverables/licenses/python/annotated-types-0.8.0/)（1份） |
| anyio | 4.15.1 | 传递：运行时与开发共享 | MIT | [许可文件目录](../deliverables/licenses/python/anyio-4.15.1/)（1份） |
| certifi | 2026.7.22 | 开发/测试传递 | MPL-2.0（legacy License字段） | [许可文件目录](../deliverables/licenses/python/certifi-2026.7.22/)（1份） |
| click | 8.5.0 | 运行时传递 | BSD-3-Clause | [许可文件目录](../deliverables/licenses/python/click-8.5.0/)（1份） |
| colorama | 0.4.6 | 开发/测试传递 | BSD License | [许可文件目录](../deliverables/licenses/python/colorama-0.4.6/)（1份） |
| fastapi | 0.142.2 | 运行时直接（源码导入推定） | MIT | [许可文件目录](../deliverables/licenses/python/fastapi-0.142.2/)（1份） |
| h11 | 0.16.0 | 传递：运行时与开发共享 | MIT（legacy License字段） | [许可文件目录](../deliverables/licenses/python/h11-0.16.0/)（1份） |
| httpcore | 1.0.9 | 开发/测试传递 | BSD-3-Clause | [许可文件目录](../deliverables/licenses/python/httpcore-1.0.9/)（1份） |
| httpx | 0.28.1 | 开发/测试/工具直接（源码导入推定） | BSD-3-Clause（legacy License字段） | [许可文件目录](../deliverables/licenses/python/httpx-0.28.1/)（1份） |
| idna | 3.20 | 传递：运行时与开发共享 | BSD-3-Clause | [许可文件目录](../deliverables/licenses/python/idna-3.20/)（1份） |
| iniconfig | 2.3.0 | 开发/测试传递 | MIT | [许可文件目录](../deliverables/licenses/python/iniconfig-2.3.0/)（1份） |
| numpy | 2.5.3 | 运行时直接（源码导入推定） | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | [许可文件目录](../deliverables/licenses/python/numpy-2.5.3/)（19份） |
| opentelemetry-api | 1.45.0 | 运行时传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/python/opentelemetry-api-1.45.0/)（1份） |
| packaging | 26.3 | 开发/测试传递 | Apache-2.0 OR BSD-2-Clause | [许可文件目录](../deliverables/licenses/python/packaging-26.3/)（3份） |
| pillow | 12.3.0 | 运行时直接（源码导入推定） | MIT-CMU | [许可文件目录](../deliverables/licenses/python/pillow-12.3.0/)（1份） |
| pluggy | 1.6.0 | 开发/测试传递 | MIT（legacy License字段） | [许可文件目录](../deliverables/licenses/python/pluggy-1.6.0/)（1份） |
| psutil | 7.2.2 | 开发/测试/工具直接（源码导入推定） | BSD-3-Clause（legacy License字段） | [许可文件目录](../deliverables/licenses/python/psutil-7.2.2/)（1份） |
| pydantic | 2.13.5 | 运行时直接（源码导入推定） | MIT | [许可文件目录](../deliverables/licenses/python/pydantic-2.13.5/)（1份） |
| pydantic-core | 2.46.5 | 运行时传递 | MIT | [许可文件目录](../deliverables/licenses/python/pydantic-core-2.46.5/)（1份） |
| pygments | 2.21.0 | 开发/测试传递 | BSD-2-Clause | [许可文件目录](../deliverables/licenses/python/pygments-2.21.0/)（1份） |
| pytest | 9.1.1 | 开发/测试/工具直接（源码导入推定） | MIT | [许可文件目录](../deliverables/licenses/python/pytest-9.1.1/)（1份） |
| scipy | 1.18.1 | 运行时数值扩展（源码当前未见调用） | Copyright (c) 2001-2002 Enthought, Inc. 2003, SciPy Developers.（legacy License字段） | [许可文件目录](../deliverables/licenses/python/scipy-1.18.1/)（5份） |
| starlette | 1.7.0 | 运行时传递 | BSD-3-Clause | [许可文件目录](../deliverables/licenses/python/starlette-1.7.0/)（1份） |
| typing-extensions | 4.16.0 | 传递：运行时与开发共享 | PSF-2.0 | [许可文件目录](../deliverables/licenses/python/typing-extensions-4.16.0/)（1份） |
| typing-inspection | 0.4.4 | 运行时传递 | MIT | [许可文件目录](../deliverables/licenses/python/typing-inspection-0.4.4/)（1份） |
| uvicorn | 0.54.0 | 运行时直接（源码导入推定） | BSD-3-Clause | [许可文件目录](../deliverables/licenses/python/uvicorn-0.54.0/)（1份） |

Python正文存放在 `deliverables/licenses/python/<包>-<版本>/`；每个版本目录中的文本均对应安装distribution所附文件，NumPy/SciPy含若干组件许可或NOTICE。

## JavaScript：frontend/package-lock.json

package-lock列出完整依赖图，包括当前Windows/架构没有安装的其他操作系统可选二进制包。直接依赖类别来自package.json顶层dependencies/devDependencies；其余按lock dev标记归为生产/开发传递项。lock内平台替代包逐项列明版本与license字段。

| 包 | 精确锁定版本 | 分组 | 许可metadata | 许可正文/状态 |
|---|---:|---|---|---|
| @dimforge/rapier3d-compat | 0.12.0 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/@dimforge_rapier3d-compat-0.12.0/) |
| @jridgewell/resolve-uri | 3.1.2 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@jridgewell_resolve-uri-3.1.2/) |
| @jridgewell/sourcemap-codec | 1.6.0 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@jridgewell_sourcemap-codec-1.6.0/) |
| @jridgewell/trace-mapping | 0.3.31 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@jridgewell_trace-mapping-0.3.31/) |
| @oxc-project/types | 0.152.0 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@oxc-project_types-0.152.0/) |
| @playwright/test | 1.63.0 | 开发/测试直接 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/@playwright_test-1.63.0/) |
| @rolldown/binding-android-arm-eabi | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-android-arm64 | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-darwin-arm64 | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-darwin-x64 | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-freebsd-x64 | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-arm-gnueabihf | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-arm64-gnu | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-arm64-musl | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-ppc64-gnu | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-s390x-gnu | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-x64-gnu | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-linux-x64-musl | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-openharmony-arm64 | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-win32-arm64-msvc | 1.2.12 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| @rolldown/binding-win32-x64-msvc | 1.2.12 | 开发传递 | MIT | [官方v1.2.12仓库许可文本](../deliverables/licenses/npm/@rolldown_binding-win32-x64-msvc-1.2.12/LICENSE)（npm包内缺文件；来源见下文） |
| @rolldown/pluginutils | 1.0.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@rolldown_pluginutils-1.0.1/) |
| @tweenjs/tween.js | 23.1.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@tweenjs_tween.js-23.1.3/) |
| @types/chai | 5.2.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_chai-5.2.3/) |
| @types/deep-eql | 4.0.2 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_deep-eql-4.0.2/) |
| @types/estree | 1.0.9 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_estree-1.0.9/) |
| @types/react | 19.3.0 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_react-19.3.0/) |
| @types/react-dom | 19.3.0 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_react-dom-19.3.0/) |
| @types/stats.js | 0.17.4 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_stats.js-0.17.4/) |
| @types/three | 0.186.0 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_three-0.186.0/) |
| @types/webxr | 0.5.24 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@types_webxr-0.5.24/) |
| @typescript/typescript-aix-ppc64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-darwin-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-darwin-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-freebsd-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-freebsd-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-arm | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-loong64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-mips64el | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-ppc64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-riscv64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-s390x | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-linux-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-netbsd-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-netbsd-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-openbsd-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-openbsd-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-sunos-x64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-win32-arm64 | 7.0.2 | 开发可选平台项（当前环境未安装） | Apache-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| @typescript/typescript-win32-x64 | 7.0.2 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/@typescript_typescript-win32-x64-7.0.2/) |
| @vitejs/plugin-react | 6.1.1 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/@vitejs_plugin-react-6.1.1/) |
| @vitest/mocker | 5.0.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@vitest_mocker-5.0.3/) |
| @vitest/spy | 5.0.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/@vitest_spy-5.0.3/) |
| assertion-error | 2.0.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/assertion-error-2.0.1/) |
| chai | 6.3.0 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/chai-6.3.0/) |
| csstype | 3.2.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/csstype-3.2.3/) |
| detect-libc | 2.1.2 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/detect-libc-2.1.2/) |
| es-module-lexer | 2.3.2 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/es-module-lexer-2.3.2/) |
| estree-walker | 3.0.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/estree-walker-3.0.3/) |
| expect-type | 1.4.0 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/expect-type-1.4.0/) |
| fdir | 6.5.0 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/fdir-6.5.0/) |
| fflate | 0.8.3 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/fflate-0.8.3/) |
| fsevents | 2.3.3 | 开发可选平台项（当前环境未安装） | MIT | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss | 1.33.0 | 开发传递 | MPL-2.0 | [许可文件目录](../deliverables/licenses/npm/lightningcss-1.33.0/) |
| lightningcss-android-arm64 | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-darwin-arm64 | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-darwin-x64 | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-freebsd-x64 | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-linux-arm-gnueabihf | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-linux-arm64-gnu | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-linux-arm64-musl | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-linux-x64-gnu | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-linux-x64-musl | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-win32-arm64-msvc | 1.33.0 | 开发可选平台项（当前环境未安装） | MPL-2.0 | 未安装：未复制许可文本，按lock metadata列示 |
| lightningcss-win32-x64-msvc | 1.33.0 | 开发传递 | MPL-2.0 | [许可文件目录](../deliverables/licenses/npm/lightningcss-win32-x64-msvc-1.33.0/) |
| magic-string | 1.4.2 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/magic-string-1.4.2/) |
| meshoptimizer | 1.1.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/meshoptimizer-1.1.1/) |
| nanoid | 3.3.19 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/nanoid-3.3.19/) |
| obug | 2.2.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/obug-2.2.1/) |
| picocolors | 1.1.1 | 开发传递 | ISC | [许可文件目录](../deliverables/licenses/npm/picocolors-1.1.1/) |
| picomatch | 4.0.7 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/picomatch-4.0.7/) |
| playwright | 1.63.0 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/playwright-1.63.0/) |
| playwright-core | 1.63.0 | 开发传递 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/playwright-core-1.63.0/) |
| postcss | 8.5.28 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/postcss-8.5.28/) |
| react | 19.3.0 | 生产直接 | MIT | [许可文件目录](../deliverables/licenses/npm/react-19.3.0/) |
| react-dom | 19.3.0 | 生产直接 | MIT | [许可文件目录](../deliverables/licenses/npm/react-dom-19.3.0/) |
| rolldown | 1.2.12 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/rolldown-1.2.12/) |
| scheduler | 0.28.0 | 生产传递 | MIT | [许可文件目录](../deliverables/licenses/npm/scheduler-0.28.0/) |
| source-map-js | 1.2.2 | 开发传递 | BSD-3-Clause | [许可文件目录](../deliverables/licenses/npm/source-map-js-1.2.2/) |
| std-env | 4.3.0 | 开发传递 | MIT | [官方v4.3.0仓库许可文本](../deliverables/licenses/npm/std-env-4.3.0/LICENCE)（npm包内缺文件；来源见下文） |
| three | 0.186.1 | 生产直接 | MIT | [许可文件目录](../deliverables/licenses/npm/three-0.186.1/) |
| tinybench | 6.2.0 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/tinybench-6.2.0/) |
| tinyexec | 1.3.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/tinyexec-1.3.1/) |
| tinyglobby | 0.2.17 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/tinyglobby-0.2.17/) |
| typescript | 7.0.2 | 开发/测试直接 | Apache-2.0 | [许可文件目录](../deliverables/licenses/npm/typescript-7.0.2/) |
| vite | 8.3.1 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/vite-8.3.1/) |
| vitest | 5.0.3 | 开发/测试直接 | MIT | [许可文件目录](../deliverables/licenses/npm/vitest-5.0.3/) |
| why-is-node-running | 3.2.1 | 开发传递 | MIT | [许可文件目录](../deliverables/licenses/npm/why-is-node-running-3.2.1/) |

npm正文存放在 `deliverables/licenses/npm/<包>-<版本>/`。下列两份来自对应官方发布tag仓库，并非从包内补造；npm安装包没有携带其许可文件，故发布前仍应结合拟分发形态复核声明适用性。

| npm包与锁定来源 | 官方精确版本来源 | 添加的正文与SHA-256 |
|---|---|---|
| `std-env@4.3.0`；锁文件tarball `https://registry.npmjs.org/std-env/-/std-env-4.3.0.tgz`，integrity `sha512-OtU/EgQ1kIm5KwqQpBC6ZEMXrZRui11w8zgfTWp8cdO9B8OaPsbA8bTHO2P+HNo1VlUTGMVBwPhydu6poeXiag==` | [unjs/std-env v4.3.0 LICENCE](https://raw.githubusercontent.com/unjs/std-env/v4.3.0/LICENCE)及同tag [package.json](https://raw.githubusercontent.com/unjs/std-env/v4.3.0/package.json)（name/version/MIT一致） | `deliverables/licenses/npm/std-env-4.3.0/LICENCE`；SHA-256 `a6f36438e46fb911859f3b9c4cad045ba64e1af3d8f4512c60258fa2d7552d28` |
| `@rolldown/binding-win32-x64-msvc@1.2.12`；锁文件tarball `https://registry.npmjs.org/@rolldown/binding-win32-x64-msvc/-/binding-win32-x64-msvc-1.2.12.tgz`，integrity `sha512-WIw2haVKwjuYdXkHaoC0mF8Le71TuCBxjrdKqLbJGctbBABj+ClfmNvtbOnzpq3RokNo5+V1qhtSzJyXorsklQ==` | [rolldown v1.2.12 root LICENSE](https://raw.githubusercontent.com/rolldown/rolldown/v1.2.12/LICENSE)；对应tag的[`packages/rolldown/package.json`](https://raw.githubusercontent.com/rolldown/rolldown/v1.2.12/packages/rolldown/package.json)声明版本1.2.12和MIT，平台binding由该包发布流程生成 | `deliverables/licenses/npm/@rolldown_binding-win32-x64-msvc-1.2.12/LICENSE`；SHA-256 `23ecfff35a5a2e80d92142f75228912c3b1abc4b5a8337a821ff4397e2f9f734` |

两份远端原始字节均直接取自上述HTTPS官方tag文件；取件日期2026-10-01，表中哈希对交付目录文件计算并与远端原始字节一致。`work/logs/P7-LICENSE-AUDIT.txt`逐项记录原有110份正文的锁定版本、已安装包/RECORD来源和SHA-256，110项匹配、0项不符；新加的2份另以官方tag逐字节核对。44个其他平台optional项未安装且未复制其许可文本。

本工作区以应用源码和锁文件作为交付输入，初始化时在目标机器按锁文件安装依赖；当前附件同时包含本机已安装Windows包的许可正文。当前未预装44个其他平台可选包的二进制或许可文本。若后续交付包改为预装平台二进制，须在目标平台重新安装/审计对应实际包，并把其许可和NOTICE一并纳入交付。

## 发布前刷新要求

- 正式发布前在同一冻结提交中重新安装锁文件并生成此清单，确认实际打包依赖和安装包版本一致。
- 逐项解决`UNKNOWN（待核）`、锁定额外项、版本不匹配和缺少许可正文；核验全部NOTICE与商标声明。
- 对未安装平台包，在目标发行平台获取包后补齐准确元数据和许可正文，不以当前Windows副本推断。
- 核对许可与最终分发形态兼容，并在产品包中保留适用声明/源码提供方式；确认截图、字体和其他素材的来源。
