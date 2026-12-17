<img src="docs/visual/banner.svg" width="100%" alt="3D wireless coverage planner" />

<p align="center"><a href="README_CN.md">中文</a> &nbsp;·&nbsp; <a href="benchmark.py">Reproduce</a> &nbsp;·&nbsp; <a href="docs/v1.1/user-guide.md">Guide</a> &nbsp;·&nbsp; <a href="docs/v1.1/model-spec.md">Radio model</a> &nbsp;·&nbsp; <a href="LICENSE">MIT</a> &nbsp;·&nbsp; <a href="https://github.com/ihffu3">Yuchang Zhu</a></p>

<h1 align="center">3D wireless coverage planner</h1>

<p align="center"><strong>45.12% → 79.17%</strong> campus coverage in simulation, with a limit of three base stations and 120 evaluations.</p>

This local planning tool lets you edit buildings and candidate sites, compare coverage maps and trace a result back to the exact inputs.

<img src="docs/campus.svg" width="100%" alt="Initial and optimized campus coverage, with buildings masked." />

## Reproduce the comparison

Each synthetic scene starts with three stations. The optimizer chooses up to three sites from twelve candidates and selects transmit power. Both layouts use the same building mask, propagation model and 1.5 m receiver plane. A grid cell counts toward coverage at received power ≥ −95 dBm and SINR ≥ 5 dB. The denominator is eligible outdoor area.

| Synthetic scene | Grid spacing | Initial | Optimized |
| --- | ---: | ---: | ---: |
| Campus | 5 m | 45.12% | 79.17% |
| Office park | 2.5 m | 52.29% | 84.60% |
| Industrial park | 2.5 m | 48.81% | 80.57% |

The reference run used the legacy search, seed 61, 120 evaluations and a 30 s limit per scene. All runs exhausted the evaluation budget before reaching the 95% target. A slower machine may hit the time limit first. These are simulation results. Field accuracy and global optimality remain unverified.

Use a clean Python 3.13 environment. The benchmark checks the displayed percentages and can run without the browser UI.

```sh
python -m pip install -r backend/requirements.lock
python benchmark.py
python scripts/coverage_map.py
python -m pytest -q
```

## Explore the workbench

With Node.js 24 installed, build the React / TypeScript / Three.js frontend and start the FastAPI service.

```sh
cd frontend
npm ci
npm test
npm run build
cd ..
python scripts/run_server.py 8765
```

Open [the local workbench](http://127.0.0.1:8765), load a campus example and run a simulation before optimizing. The interface is in Chinese. Windows users can also run `初始化.cmd` once, then `启动.cmd` and `停止.cmd`.

- [Radio engine](backend/engine.py) and [evaluation cache](backend/evaluation.py) compute path loss, antenna gain, obstruction, co-channel interference and area-weighted statistics.
- [Placement search](backend/optimizer.py) compares the default strategy and a seeded multi-start option under a shared evaluation budget.
- [Experiment storage](backend/storage.py) keeps snapshots and hashes in local files and SQLite. [Diagnostics](backend/diagnostics.py) support multi-height analysis.

The original code is available under the [MIT license](LICENSE). See the [dependency notices](docs/third-party-licenses.md) for third-party terms.
