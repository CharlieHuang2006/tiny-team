# S2-29 整卡 dump：首轮缺口与补抓（2026-11-30 13:47–14:13，Atlas）

这里是**临时工具**，不是交付代码：`code/` 一个字没动（边界）。脚本全部先跑在 `/tmp`，
跑通后原样归档到这里，sha256 见文末；没有单测（见 §4 的说明，不把未测脚本塞进 `code/`
冒充交付）。

## 1. 事实

- 首轮 `/tmp/s229_dump.sh`（段 0/4000/8000/12000 + 末段 `--all`，显式顺序合并）：
  段 0–3 各 4000 条、`missing 0`；末段 `--all` 13:37:18–13:47:19，写 2252 条、
  `missing 516`，`tail exit=4`。
- 合并后 `bb_verify`：`ok:false`、`n:18252`、`first_break {type:"deleted", seq:17532,
  detail:"expected seq 17532, found 17564"}`。**`deleted` = dump 有缺口，不是链被改**；
  缺口是 17532–17563、17596–17599、17732–17763、17796–17799、17932–17963、
  17996–18031、18064–18099、18132–18231、18264–18299、18432–18531、18564–18599、
  18700–18767（共 516 条；末段最大只到 18699）。

## 2. 根因（先测行为，不看代码猜）

- 单发 `BBQ|17933|1`：**2.08 s** 后完整回 2 个片段 + `BBX|17933|1`，连问 3 次 3 次都到
  （`s229_probe_single.py`，输出在工单 §8.1）。
- 也就是说卡上记录**读得出来**，慢的是应答延迟。
- `bb_fetch._request()` 用 `IDLE_S = 1.0 s` 的静默判“这次请求结束”，而卡的应答要 ~2 s；
  `bb_fetch.fetch()` 每个 chunk 新建一个 `Assembler`，迟到的片段落进下一次 fetch 的
  Assembler，按 seq 存进去但那次 fetch 只上报自己的范围 ⇒ 该条被判 `no fragment arrived`，
  下一轮再问、再丢。重试次数加多少都没用（首轮 `--tries 8`、补抓 `--tries 20` 都丢）。

## 3. 修法（不改工具文件）

- `s229_refetch.py`：跑自己的进程，把 `bb_fetch.IDLE_S` 抬到 8 s（`--idle`），
  `--timeout 30`、`--gap 0.2`、`--chunk 8`，输出标准 `BBD|` dump（`F.emit_dump`）。
- `s229_refetch_all.sh`：按上面 12 个缺口区间逐段重抓，每段都 `missing 0`、exit 0，
  13:58–14:07 完成。
- `s229_merge.py`：**显式文件列表**（不用 glob，S2-27 §6.1 的坑）、按 seq 重组片段、
  重复 seq 只允许逐字节相同，有差异或缺口就 exit 2，绝不“悄悄留一份”。
- 已知的一次浪费：`s229_repair.sh`（`--tries 20`、不抬 `IDLE_S`）是错的方向，
  跑到 17996 段被我 kill，`s229_merge.py` 里不再引用它；留在归档里是为了让下一个人
  看见“加 tries 不管用”这件事。

## 4. 结果

- 合并：18,768 条、seq 0–18767、0 洞、重复片段 160 条全同、0 差异。
- `bb_verify`：`ok:true`、`n:18768`、`first_break:null`、`head 16a388ea…f2`。
- `s210_chain_check`：matched 2141、field_mismatch 0、missing 87（= `task_check` 拒的
  87 行，`seq=null`，从不上链）、extra 5821（全部 seq < 16627，旧账）。

## 5. 没测到什么（说清楚）

- `s229_refetch.py` 没有单测：它的实体只有参数接线 + `bb_fetch.fetch`，真正要证明的是
  “卡上这 516 条读得回来”，证据是**卡上的实跑**（12 段 516/516，每段 `missing 0`）。
- `s229_merge.py` 的正确性证据是实跑（18,768 条 0 洞、160 条重复全同）与“缺口/差异就
  报错”的代码路径；同样没有单测，所以它留在归档而不是 `code/`。
- 建议下一轮单开工单修 `bb_fetch`：`IDLE_S` 应按应答延迟自适应，或 `fetch()` 的
  Assembler 跨 chunk 复用并把迟到片段还给所属 seq。**S2-29 边界内不改。**

## 6. sha256

```
564beb68e5acb8793ef77337cc1e08fc763d408eb5f1b49d32b64db5e9d5ecdd  s229_merge.py
fa44b2f5decdf08e556986a54525b80633af4a90d966b1e6f61ce4831cec9a84  s229_probe_single.py
a4079ed1af03019614c229834fd41fa5fd38c3c6f0146a3e93ed9bb7cbc40437  s229_refetch.py
4764806b5aad195fdb72bdbe6266d021269e8fed045d5c7dd6e76fd0526618b3  s229_refetch_all.sh
095bc10c67497b26e01770636bce0a3ba7a21ed8f297414ff64eba0991e4053f  s229_repair.sh
```
