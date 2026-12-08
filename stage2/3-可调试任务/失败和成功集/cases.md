# 子项目 3 失败和成功集（S2-08）

每案一条：**条件 / 现象 / 原因 / 结论**。失败案是黄金数据：它们各自对应一条现在还在生效的
构建约束或测试。

## 成功案

### 成功 1：37 份 bug 写法一次 dry-run 全部按预期 verdict
- 条件：10 题 × 6 用例，每题 1 份参考解 + 3–4 份 bug；每份 bug 声明预期 verdict。
- 现象：`S2-08-dryrun.jsonl` 282 行；参考解 60/60 PASS；bug 写法判 PASS = **0**；
  `verdicts_seen` = FAIL/ERROR/TIMEOUT/MEMORY/REJECTED/PASS 六种全出现；
  CPython 地面真值 60/60 一致（`cp_mismatch: []`）。
- 原因：判定链（编译期禁项 → 运行期 lockdown → 200 ms → 256 KiB 堆 → 类型/严格比较）
  每一环都真的跑，不是靠静态正则猜。
- 结论：首版"可调试任务"闭环成立；后续加题直接复用同一判定链。

### 成功 2：import 禁令必须走 builtins override dict，删名字无效
- 条件：先按"从 builtins 删 `__import__`"的思路做，读 `py/runtime.c:1538` 发现
  `mp_import_name()` 在字典里找不到时会兜底调 `mp_builtin___import__`。
- 现象：删名字后 `import os` 仍走兜底（只是模块不存在才报错），`import builtins` 仍成功。
- 原因：兜底路径绕过 builtins 表；只有 `mp_module_builtins_override_dict` 里的 `__import__`
  会被优先调用（`py/objmodule.c:91` 是写它的入口）。
- 结论：Mac 和板端都改成"往 builtins 写一个必定抛错的 `__import__`"；测试用
  `import builtins`（该模块确实存在）证明禁令本身生效，而不是"模块没编"。

### 成功 3：沙箱变异三处，对应测试各自变红
- 条件：分别改坏 import 禁令、200 ms、256 KiB 堆。
- 现象：`S2-08-mutations.txt` 三条 `FAILED`，断言分别是 `'PASS' != 'ERROR'`、
  `'PASS' != 'TIMEOUT'`、`'FAIL' != 'MEMORY'`；还原后 75 条全绿。
- 原因：每条预算都有独立的红测试，且这些测试不依赖别的规则（堆测试返回标量，避开结果长度白名单）。
- 结论：L01 的"关键行为至少做一个变异"落实；以后改沙箱先跑这三条。

### 成功 4：1 MB 默认分区实测放不下
- 条件：按现有默认分区表编 "S2 固件 + MicroPython"。
- 现象：链接通过，分区检查报 `Partition 'factory' ... overflow 0x1410`（5136 B）。
- 原因：S2 固件本身 B 已 953,584 B（1 MB 的 91%），MicroPython 再 +100 KB。
- 结论：改分区表不是"预留"，是必须；新表 2 MB，实测余量 50–55%。

## 失败案

### 失败 1：MINIMUM ROM level 编不过 unix port
- 条件：`MICROPY_CONFIG_ROM_LEVEL_MINIMUM` 起手。
- 现象：`main.c:218 mp_repl_get_ps1` 未声明、`unix_mphal.c:65 mp_kbd_exception` 不存在。
- 原因：ports/unix 的 main/unix_mphal 假设 REPL 与 KBD 例外存在（属 EXTRA 级）。
- 结论：共享配置改用 CORE，REPL 只在 unix variant 里 `#undef` 后重开（板端 embed 不需要）。

### 失败 2：macOS 上关线程编不过（上游 v1.29.0 缺陷）
- 条件：`MICROPY_PY_THREAD=0`。
- 现象：`mpthreadport.c:401` 的 `pthread_self`/`pthread_mach_thread_np` 未声明；
  `main.c:396 mp_thread_set_realtime` 未声明。
- 原因：`mp_thread_set_realtime()` 在 `#if MICROPY_PY_THREAD` 块**外面**（注释写"used even
  when disabled"），但 `<pthread.h>` 只在块内 include；main.c 调用处也没声明。
- 结论：不改上游；构建加 `-include pthread.h -include ports/unix/mpthreadport.h`。
  这也解释为什么模型里线程代码"编进去了但不可达"——运行期 import 封死，板端 embed 根本没有线程文件。

### 失败 3：Apple clang 把上游 warning 当错
- 条件：默认 `-Werror`。
- 现象：`py/parse.c:443 comparison of integers of different signs [-Werror,-Wsign-compare]`。
- 原因：新版 Apple clang 更严，上游未适配。
- 结论：`CFLAGS_EXTRA=-Wno-error`（只降级 warning，不改代码、不改 tag）。

### 失败 4：改配置后复用 build 目录，链接找不到新模块符号
- 条件：从 JSON/BINASCII=1 改成 0 后直接在原 build 目录 `make`。
- 现象：`_mp_module_json referenced from ...`（moduledefs 还是旧的）。
- 原因：qstr/moduledefs 的依赖没覆盖"配置变了"，make 不重生成。
- 结论：配置变更必须删 build 目录重编（`build_unix_model.sh` 的新目录路径写进框架）。

### 失败 5：json 模块把 io.StringIO 拖进来
- 条件：`MICROPY_PY_JSON=1`。
- 现象：链接 `_mp_type_stringio` undefined。
- 原因：`json.loads` 依赖 io；而 io 在禁用表里。
- 结论：线上 payload 改成 Python 字面量 `repr((args, expect))`，两边都用编译路径解析，不引入 io。

### 失败 6：`-DS2_MPY_PKG` 传不进组件依赖扫描
- 条件：IDF 组件用 cache 变量读 package 路径。
- 现象：`S2_MPY_PKG must point at the generated embed package`（第一次 configure）。
- 原因：requirements 扫描是另一个 `cmake -P` 进程，只带 build properties，不带 -D cache。
- 结论：组件从环境变量读（`$ENV{S2_MPY_PKG}`），构建脚本 export。

### 失败 7：`--whole-archive` 也挡不住 `--gc-sections`
- 条件：组件用 WHOLE_ARCHIVE，但 bench main 还没调用解释器。
- 现象：app 只有 270,320 B，`nm | grep mp_` 只有 23 个符号，`s2_mpy_init` 不存在。
- 原因：整档把 .o 拉进来，但 `-ffunction-sections -Wl,--gc-sections` 又把没人引用的函数全删了。
- 结论：加链接根 `-Wl,--undefined=s2_mpy_exec`，让"编译并执行"整条路径必须保留；
  量到的才是 S2-09 真正要付的体积。

### 失败 8：SDKCONFIG_DEFAULTS 少了基线的三个文件
- 条件：只传 `sdkconfig.defaults + sdkconfig.defaults.s2judge`。
- 现象：`CONFIG_BENCH_JUDGE` 没开（它 depends on BENCH_MESH），app 268 KB，与基线不可比。
- 原因：基线 B 用 `sdkconfig.t16-edge + usb + s2bb + s2judge`；A 用 `t16-edge + s2judge`。
- 结论：构建脚本按 `build-s2-judge-A` / `build-s2-judge2-B` 的 CMakeCache 逐字复制配方；
  改默认值后必须删 build 目录里的 sdkconfig 才会生效。

### 失败 9：Xtensa 手写 nlr 的 `j` 跳转超范围
- 条件：embed 包默认用 `py/nlrxtensa.c`。
- 现象：`dangerous relocation: j: cannot encode: nlr_push_tail`。
- 原因：内联汇编里的直接跳转在大 app 里超过编码范围，`-mlongcalls` 管不到内联汇编。
- 结论：与官方 ports/esp32 一致，用 `MICROPY_NLR_SETJMP=1`（`mpconfigport.h:20` 同款）。

### 失败 10：`__assert_func` 双重定义
- 条件：embed_util.c 在非 NDEBUG 下定义 `__assert_func`，IDF 的 newlib 也定义（且 `-u`）。
- 现象：`multiple definition of __assert_func`。
- 原因：两个 release 约定不一致。
- 结论：组件加 `-DNDEBUG`（MicroPython 自己的 release 也这么做）。

### 失败 11：builtinimport 要文件系统钩子
- 条件：编译路径让 `builtinimport.o` 进链接。
- 现象：`undefined reference to mp_import_stat / mp_lexer_new_from_file`。
- 原因：embed port 假设调用方提供文件系统。
- 结论：glue 里提供"拒绝式"实现（`MP_IMPORT_STAT_NO_EXIST` / 抛 ImportError），
  与 lockdown 的回答一致，不偷偷开一个文件系统。

### 失败 12：出题时 args 写法错，dry-run 立刻抓出
- 条件：task 1 的用例写成 `([], 0)` 表示"参数是空列表"。
- 现象：整题 6 个用例全 `TypeError`（函数要 1 个参数，收到 0 个），参考解也不 PASS。
- 原因：`args` 是**参数列表**，传一个列表要写成 `[[]]`。
- 结论：`task_client --dry-run` 把出题错误和代码错误分开暴露；`test_check` 之外再加一条
  "参考解必须全 PASS" 的闸门（已进 dry_run 的 `ref_failures`）。

### 失败 13：`str.capitalize()` 在沙箱里不存在
- 条件：bug 写法 `ignores_spaces` 用 `s.capitalize()`，预期 FAIL。
- 现象：实际 `ERROR / AttributeError`，dry-run 的 `unexpected` 列表抓到。
- 原因：CORE 配置下字符串方法不全；这是 MicroPython 与 CPython 的真实差异。

---

# S2-09 追记（上板）

## 成功案

### 成功 5：整卡 10231 条一次读完、0 断链；S2-07 窗口 373 条单独可验
- 条件：S2-07 验收留的边界（原始链字节没存），要求整卡 `bb_fetch` + `bb_verify`。
- 现象：`S2-09-fullcard.dump` 10,231 条、2,256,856 B，`bb_verify` OK、0 断链；
  切出 `[9817, 10190)` = 373 条，`bb_verify --start 9817` 逐条链上（`S2-09-window.txt`）。
- 原因：dump 走的是"按 seq 补洞 + 每条按自身字节校验"，不是"收到什么算什么"。
- 结论：S2-07 的链现在有整卡字节作证，不再只靠 Mac 的影子日志。

### 成功 6：新固件上板启动，MicroPython 车道自带 banner
- 条件：只烧 0x8000（2 MB 表）+ 0x10000（app），bootloader 不动。
- 现象：`S2-09-drill-A-new-boot.log:112` 有
  `s2task: MPYBOOT|micropython|heap=262144|limit_ms=200|ready=1`；
  `:10` SPI Flash Size 8MB、`:65` 仍是 `chaos-run unit A`。
- 原因：`s2_task_start()` 在 `app_main` 里起队列/任务后打一行 banner 并广播一次。
- 结论：回滚演练第 2 步有可判的"新固件真的起来了"证据，不靠猜。

### 成功 7（缺口 1 的落地）：只认字面量的解析树，规则来自实测而不是猜
- 条件：S2-08 验收指出 payload 会在封锁之前带完整 builtins 求值。
- 现象：用同版本解析器 dump 出 `(([1,3],5),6)`、`-3`、`(1,)`、`1,2`、`f(1)`、`a.b`、
  `[1][0]`、`{1:2}`、`[i for i in []]` 的树（`S2-09-parse-trees.txt`），
  板端允许清单据此定：`eval_input/eval_input_2/atom_paren/atom_bracket/
  testlist_comp/testlist_star_expr/const_object` + int/str/True/False/None；
  其余一律 REJECTED。
- 原因：`-3`、`1+1` 在解析期就折叠成 int；`(1,)` 折叠成 `const_object`，所以
  const 里的值还要过值白名单（`2**40` 折叠成 `int(0)`）。
- 结论：Mac 侧 `literal_payload_reasons()` 同规则、有测试；板端求值在 lockdown 之后。

## 失败案

### 失败 14：`--after no_reset` 写在子命令后面 → 回滚写直接失败
- 条件：S2-08 缺口 2 要求"写回后、启动前读回比 sha"，脚本写成
  `write_flash 0x0 bak --after no_reset`。
- 现象：esptool 4.12 报 `unrecognized arguments: --after no_reset`，exit 2；
  板子仍停在**新固件**上，随后的 8 MB 读回读到的是新固件内容，sha 必然不等。
- 原因：`--after` 是 esptool 的**全局**选项，必须写在子命令前面。
- 结论：改成 `--after no_reset write_flash ...`，读回也加 `--before no_reset`
  （否则读之前那次复位会把恢复好的 app 启动起来，NVS/phy_init 一写，sha 又不等了）。
  演练脚本 `tools/s209_drill.py` 把这两条写死，`S2-09-drill-A.log` 保留第一次的现场。

### 失败 15：embed 包不带全部 `py/*.h`
- 条件：板端任务要用 `mp_map_lookup`（查 entry）和 `mp_sched_keyboard_interrupt`（超时）。
- 现象：`fatal error: py/map.h: No such file`、`py/scheduler.h: No such file`
  —— `ports/embed` 生成的包头只含白名单里那些头文件。
- 原因：embed 包是"对外 API 的最小子集"，不是整棵 `py/`。
- 结论：entry 查表改用 `mp_obj_dict_get`（`obj.h` 里就有）并包在独立 nlr 里把
  `KeyError` 读成 `no_entry`；`mp_sched_keyboard_interrupt` 由 `runtime.h` 声明，
  不需要 scheduler.h。

### 失败 16：游离的一行 `#include "py/grammar.h"` 让规则枚举全乱
- 条件：`s2_task.c` 顶部 include 列表里多留了一行 `#include "py/grammar.h"`。
- 现象：xtensa gcc 在 `py/grammar.h:35` 报 `expected ')' before '(' token`，随后
  "invalid storage class for function" 一大串；同代码在 clang 下不报。
- 原因：那一行 include 在 `DEF_RULE*/`DEF_RULE_NC` 宏定义之前，`DEF_RULE_NC` 没被定义，
  `and_ident(2)` 被当成普通 C 文本解析；`DEF_RULE` 恰好由上一处残留定义展开，所以只炸两行。
- 结论：规则枚举只能"宏定义 → include → undef"三件套紧贴出现；删掉游离 include 后编译通过。


### 失败 17：`mp_obj_list_t` 和 `mp_obj_tuple_t` 布局不同（把 list 当 tuple 读 → 空指针 panic）
- 条件：`value_ok()`/`strict_eq()` 里用 `(mp_obj_tuple_t *)` 强转同时处理 list 和 tuple。
- 现象：任务 1 的第一个用例 `(([],), 0)` 让板子 `Guru Meditation (LoadProhibited) A2=0x0`；
  改成先取 PSRAM 栈后又变成静默卡死。
- 原因：1.29 的 `mp_obj_list_t` 多一个 `alloc` 字段，`items` 指针被读成 `alloc`（0 或 4）。
- 结论：`seq_len_items()` 一处按类型分别取 `len/items`，两个调用点都走它；
  改完 282 行逐条一致（`S2-09-summary.md` §4）。

### 失败 18：`mp_parse()` 会释放 lexer，`lex->source_name` 是 use-after-free
- 条件：先 `mp_parse(lex, …)` 再 `mp_compile(&tree, lex->source_name, …)`。
- 现象：`LoadProhibited`，PC 在编译器里，A2=0x0。
- 原因：`mp_parse` 读完源码即 `mp_lexer_free`；embed 端口的示例是先存
  `qstr source_name = lex->source_name;` 再 parse。
- 结论：照抄 embed 端口的顺序；更稳的做法是直接用
  `mp_parse_compile_execute()`（builtinevex 的 exec 路径）。

### 失败 19：`mp_parse_compile_execute(…, NULL, NULL)` 不是"用当前 globals"
- 条件：想省掉自建 globals 字典，给 globals/locals 传 NULL。
- 现象：`LoadProhibited EXCVADDR=0x4`（NULL+偏移）——第一次名字查找就炸。
- 原因：该函数把 NULL 直接装进 `mp_globals_set()`。
- 结论：传真实的 `mp_globals_get()` / `mp_locals_get()`；每个用例重开解释器，
  默认 globals 本来就干净。

### 失败 20：lexer 的第一个 token 在创建时就已经读好
- 条件：源码静态检查写 `for(;;){ mp_lexer_to_next(lex); … }`。
- 现象：`import os` 没被拒（第一个 token 被跳过），后续 token 的 `vstr` 还是上一个的，
  板子照跑 → ERROR，与 Mac 的 REJECTED 不一致。
- 原因：`mp_lexer_new_from_str_len()` 结束时已经 `mp_lexer_to_next()` 一次；
  正确循环是"先看 `lex->tok_kind`、再 to_next"。
- 结论：改成 `while (lex->tok_kind != MP_TOKEN_END) { 检查; mp_lexer_to_next(lex); }`，
  6 类 REJECTED 探针全过。

### 失败 21：优先级 5 的运行器被"永不让出"的引擎任务饿死
- 条件：`s2task` 优先级 5、core 0；引擎任务优先级 6 且从不阻塞。
- 现象：任务创建成功（`create rc=1 handle=0x3fcd8964`），但 `task_main` 里第一行日志
  永远不出现；`s2_task_feed` 照收，队列 24 格被灌满（`queue full` 警告）。
- 原因：FreeRTOS 是严格优先级调度，更高优先级的就绪任务一直跑，低优先级永远轮不到。
- 结论：运行器改优先级 8；代价是单个用例期间 core 0 上引擎/判卷/黑盒任务暂停
  （≤600 ms，之后照常），写进框架 §11.6。

### 失败 22：B 板拿不到 48 KiB 连续内部 RAM → 任务栈放 PSRAM
- 条件：运行器任务栈 48 KiB（内部 RAM），A 能起，B 起不来。
- 现象：B 上 `create rc=-1`、`runner task did not start`（`heap_free=121907` 但碎片化）。
- 原因：B 还跑着卡/判卷/黑盒几条车道，内部 RAM 没有 48 KiB 连续块。
- 结论：`xTaskCreatePinnedToCoreWithCaps(..., MALLOC_CAP_SPIRAM)`，失败再退回内部 RAM；
  B 的 282 行随后全过。

### 失败 23：`MTR.got_len` 必须是**实际发出去**的字节数
- 条件：按框架 §2 字面（"未截断前长度"）填 `got_len`。
- 现象：超长输出探针的 MTR `got_len=6600` 但 MTB 只有 256 B，Mac 侧
  `task_pack.parse_reply` 判 `got_repr length mismatch`，整行当成无回包。
- 原因：`task_pack.pack_reply()` 用 `glen = len(data)`（截断后），`trunc` 单独标志。
- 结论：板端 `glen = strlen(gotbuf)`；框架 §2 那句话已改（见 §11.6）。

### 失败 24（缺口 1 的板端落地）：源码也要在板上做同一套静态拒收
- 条件：`imports_os` 这类写法在 Mac 打包时就被拒，dry-run 记 REJECTED；
  板端只做运行期封锁。
- 现象：板端 `import os` 走到运行期 → ERROR(TypeError)，与 Mac 的 REJECTED 不一致。
- 原因：判定规则写的是"打包拒收 → 根本不会上线"，对照表要求两边 verdict 一致。
- 结论：板端加 `source_ok()`：用**同一个 lexer** 扫 token，import/from/class、
  禁用名、`/`、float 字面量 → REJECTED（`exc_type=src_banned/float_literal/float_division`）。

## S2-10 失败案（A/B 双跑与进链）

### 失败 25：`bb_rec` 把新增的 `src=5` 当非法来源，整条 MTF 进不了链
- 条件：中间人配对成功并发 `MTF`，B 解析、算 payload、准备落链。
- 现象：每次回执都是 `MTFR|…|…|-`（seq = `-`），Mac 全行 `unlogged`，
  链上 `bb_seq` 一个不增（`S2-10-smoke.jsonl`：30 行、`bb_seq_missing=30`）。
- 原因：`bb_build_record()` 的合法性检查是 `m->src > BB_SRC_JUDGEFINAL`（=4），
  而 S2-10 新加的来源号是 5（`BB_SRC_TASK`）；记录在编码层被拒，`bb_store_append`
  返回 -1，回执按"没写成"回 `-`。Mac 侧 `bb_model.SRC_NAMES` 也只到 4，两边
  都不认识这个来源。
- 结论：两处比较改成 `> BB_SRC_TASK`；`bb_model` 加 `SRC_TASK=5` 与 `"task"`，
  并先写失败测试（`tests/test_model.py:TaskSource`）再改。**新增来源号要同时改
  编码层白名单和验证层名字表**，否则"链上 0 条"看起来像板子没收到。

### 失败 26：Mac 侧 `wait_mtx()` 在收到 MTX 时 `return`，同块里的 MTFR 被丢掉
- 条件：配对结果与回执几乎同时到（实测同一 read chunk，时间戳差 0–1 ms）。
- 现象：`MTFR` 明明在串口上（原始行 `MTFR|1|0|b98e…|10248`），jsonl 却写
  `bb_seq=None, unlogged=True`；看起来像"板子没落链"。
- 原因：`read_lines()` 一次返回一个 chunk 里的所有行，`wait_mtx` 碰到 MTX 就
  `return`，它后面的行已经从缓冲区取走却没有被 `_note()` 记下。
- 结论：先把整块的行过一遍（MTFR 进 `pending`），再返回匹配的 MTX；
  加回归测试 `tests/test_live.py:SameChunkReceipt`（假 Link 一次吐 MTX+MTFR）。

### 失败 27：把判卷车道的"两票都在就不许 ERROR"照搬到任务车道 → 26 行被静默丢掉
- 条件：任务本身抛异常（`div_zero`、`uses_index`、`starts_past_end`、`parses_text` 等），
  两板都回 `ERROR`。
- 现象：中间人打印 `[mt] 4/0 pair dropped: no valid run id (d5e42a7e…)`，Mac 侧
  这一行 8 s×3 次重试后 `final=None`；整轮 26 行看起来像"板子不响应"
  （`S2-10-live-attempt1-bug.jsonl`）。
- 原因：`mt_check_final()` 从 S2-05 判卷车道抄来的规则是"两边都答过 → 不许 ERROR"。
  判卷车道的 ERROR 只表示"有判官缺席"；**任务车道的 ERROR 是一个正常 verdict**
  （任务抛异常）。于是每一条两板都 ERROR 的用例在中间人侧被 builder 拒收，MTX/MTF
  都不发。
- 结论：规则收紧成"两边都是 ERROR 才允许 ERROR，否则拒绝"（C 与 Python 同步改，
  先写 `test_pair.test_two_errors_are_an_error` 再改）；向量重生成后 host C 测
  21 帧 + 3 回执仍 0 失败。**跨车道抄规则时，先问这条规则在原车道里代表什么。**

### 失败 28（未修，留给下一单）：任务返回超大整数会把整条任务车道卡死
- 条件：`def f(x): return 2**62`（值超出沙箱的值白名单；Mac 模型答 `REJECTED/bad_result`）。
- 现象：两板都不回 `MTR`（中间人 `[mt] 21/0 both silent`），**并且之后连已知能过的
  bank 1/0 也不回了**；A/B 各自 esptool 硬复位后恢复（`rst:0x1 POWERON` → 约 5 s 起来），
  再发同一条探针又卡死。复现脚本 `code/s210_probe_int.py` 与两条对照：
  `before: bank 1/0 -> PASS` / `probe: 2**62 -> None` / `after: bank 1/0 -> None`。
- 原因（未定根因）：板端 `value_ok()` 拒值的那条路径把运行器卡住（不答、也不复位），
  不像 S2-09 的 `REJECTED` 有回包。判卷/黑盒车道同时无响应，说明卡在 mesh 收包消费者
  一侧（`mesh_rx_task` → `s2_task_feed`）而不是单个用例。
- 结论：**S2-10 只做到"能稳定复现"**；2^62～2^63 的三方探针因此拿不到板端数值。
  下一单先按 systematic-debugging 查 `s2_task.c` 的值白名单/队列路径（做 3 次复位对照、
  抓板端串口日志），修好后重跑 `s210_probe_int.py` 与全题库 282 行回归。
  教训：探针任务要用**未用过的 task id**，而且一条探针卡死后必须先复位再继续，
  否则后面的"静默"会被误读成板子坏了。

## S2-09 成功案（板上）

### 失败 29（Mac 侧，已修）：心跳 msg id 每轮从 1 开始 → B 按 id 去重，9/15 条没进链
- 条件：全题库双跑里发 15 条心跳（`--heartbeat-every 3`），每条都收到 `BBA` 回执。
- 现象：卡上只找到 6 条；另外 9 条的 payload（含时间戳）在链上找不到。
- 原因：B 的心跳去重按 **msg_id**（"重发不许写两条"），而 `s210_live.py` 的 id 每轮
  从 1 重新数，与上一轮的 1..15 撞号 → 被当重发、只回执不写记录。
- 结论：`HeartbeatIds` 用 epoch 秒起头（`S2-10-hb-*` 里 5 条全新 id 5/5 进链）。
  "回执到"不等于"写入链"，两者都要各自比一次。



### 成功 8：两块板各自 282/282 与 Mac 参考模型逐字节一致
- 条件：10 题 × 6 用例 + 37 份 bug 写法，单板单跑，通道 = Mac→中间人→该板。
- 现象：A 282/282、B 282/282，verdict + got_repr 全一致；bug 写法判 PASS = 0；
  无回包 0、板子复位 0；各 104.8 s / 104.4 s（`S2-09-summary.md` §4）。
- 结论：板端语义（严格比较、值白名单、repr 截断、错误分类）与模型同；S2-10 的
  A/B 双跑可以拿同一套 frame 比对。

### 成功 9：13 条沙箱探针 A、B 全被拦住，且板子都能自己回来
- 条件：import/open/getattr/float/`/`/死循环/吞中断死循环/爆内存/深递归/超长输出/
  参数注入 + 复位后恢复。
- 现象：A 13/13、B 13/13；吞中断那条整板复位、Mac 记丢包，之后自动恢复接任务
  （`S2-09-probes-*.jsonl`）。
- 结论：看门狗兜底那条路径真的走通了，不是纸面设计。

- 结论：写进框架 §8 语义差异表；题库改用 `p[0].upper()+p[1:].lower()`。

## S2-11 失败案（大整数卡死、去重粒度、探针自伤）

### 失败 28 的续（已定根因、已修）：值检查抛异常 → 端口 `for(;;)` 空转

- 条件：`def f(): return 2**62`（正确参数：`args=[]`）。
- 现象：A 串口日志停在 `S7 call` → `S8 done rc=0`（**调用返回了**），然后没有任何 `MTR`；之后所有用例静默，约 1 分钟后仍需硬复位。S2-10 记的是“两板静默、复位才回来”。
- 原因（三处拼起来才是根因）：
  1. `value_ok()` 用 `mp_obj_get_int_maybe()`（`s2_task.c:230`）取整数值，而它在值放不进 `mp_int_t` 时会**抛 OverflowError**（`py/obj.c:358` 的注释、`py/objint_longlong.c:424-440`）；2^62 在 32 位板上正好越过这条线。
  2. `value_ok()` 在**所有 nlr 之外**被调用（`s2_task.c:708/713/738`，以及 `tree_ok()` 的 `RULE_const_object` 分支）。
  3. 这个 embed 端口的 `nlr_jump_fail()` 是 `for (;;) {}`（`port/embed_util.c:97`）——未捕获异常**不 abort、不复位**，就在优先级 8（比两个引擎的 6 高）空转，把 core 0 钉住。
- 修法：① `value_ok_safe()` 用 nlr 包住整次检查，抛出来就当“不是白名单值”（日志计数 `s_value_raises`）；② `run_case()` 外面再包一层 nlr：任何逃出来的异常都回 `ERROR|internal` 并继续服务下一条（`s_guard_hits`），`mp_embed_deinit()` 也走 `deinit_safe()`；③ 任务里抛 OverflowError 时判 `REJECTED/overflow`，和 Mac 模型（MPZ 算得出、值超白名单 → REJECTED）在同一行上一致。
- 证据：红测 `S2-11-probes-red.jsonl`（`stage=returned`、`lane_alive=false`）；修后 `S2-11-probes.jsonl`（13/13 REJECTED、13/13 `lane_alive`、`rejected_and_agreed 13`）；A 板日志的 `S8 done rc=0`（`A console, 2^62-1`）。

### 失败 30（失败→修）：run id 用了源码 sha，A 掉板 3 次只落 1 条记录

- 条件：`s210_live --mode dropA` 连做 3 次“复位 A + 派同一个用例”。
- 现象：S2-10 链上只多 1 条（`final=ERROR va=-`）；3 次派发被当成 1 次。
- 原因：`run` = `sha256(source)[:16]`，即“哪个解”而不是“哪一次派发”。B 的去重键 (task, case, run, payload) 因此把三次真实事件合成一条。
- 修法：Mac 每次派发生成一个 run id（`task_pair.dispatch_id()`：源码 sha 前 8 位 + 每派发 8 位 nonce，16 位小写 hex），随 MTU 第 5 字段上线（`task_pack.pack_task`）；中间人认第 5 字段（`mt_begin_source`，没有则退回 sha[:16] 兼容旧包）；板上 `st_feed` 接受 5 字段 MTU（`s2_task_lib.c`）。
- 证据：`S2-11-dropA.jsonl` 3 行 `ERROR / va=-`，`chain_added 1/1/1`，三个不同 run；`S2-11-dedupnew.jsonl` 同一 run 发 3 次 → `added 1`、`one_seq true`（11338 三次）。

### 失败 31（自查，失败→修）：探针自己给 `def f()` 喂了一个参数，12 条全成了 TypeError

- 条件：`s211_probes.py` 第一版把 `case["args"]` 写成 `[[]]`（意思是“一个空列表参数”），而探针源码是 `def f():`。
- 现象：12 条表达式全 `stage=raised`（S8 rc=-1），板上 ERROR、模型 REJECTED，看起来像“板上不支持大整数”；真正会卡死的 `big-arg` 那条反而被当成唯一异常。
- 原因：`pack_task` 的 `args` 是**参数列表**，`def f()` 要 `[]`；多喂一个参数就是 TypeError，而且 TypeError 先于值检查发生，把要看的东西挡在后面。
- 结论：探针/回归要先证明“这条用例真的走到了我要看的那一步”（日志 stage 就是为此存在的）；`stage=raised` 与 `stage=returned` 必须分开看。

### 成功 10：13 条越界探针三方一致、每条之后车道都还活着

- 条件：8 条大整数（2^62-1 … 2^100）+ 超长 str / 深嵌套 / 元素过多 / 自引用 list / 大整数参数，各 1 条；每条后面紧跟一条已知能过的 bank 用例。
- 现象：`S2-11-probes.jsonl` —— 13/13 模型=A=B=REJECTED（`rejected_and_agreed 13`），13/13 紧跟的 bank 用例 PASS（`lane_alive 13`），无复位、无硬复位。
### 失败 32（S2-20，失败→修）：全常量 payload 被折叠成一个对象，值深 4 的合法 expect 在 S3 被拒

- 条件：payload `((), ((((1,),),),))`（args 空、expect 四层元组，值深 4，`task_check` 判合法）。旧固件（`S2_TREE_DEPTH 8`）和新固件（11）都拒。
- 现象：板端停在 `S3 tree check`；对照探针 `((), ((1,),))`（值深 3）与 `((), ((((1,),),),))`（值深 4）在**同一固件**上一个 PASS 一个 REJECTED，深度只差一层。
- 原因：整条 payload 全是常量时 `mp_parse` 把它折成一个 `const_object`；`tree_ok` 的 `const_object` 分支对**整个** `(args, expect)` 调 `value_ok`，payload 自己的元组占掉一层值深，于是合法值深 4 变成 5。值规则本来是分别管 `args` 和 `expect` 的（S6 就是这么查）。
- 修法：`tree_ok` 的 `const_object` 分支先看折叠对象是不是 `(tuple, value)`；是就分别对两臂调 `value_ok_safe`（与 S6 同一条规则），否则保持整对象检查（大整数折叠仍会被 `value_ok_safe` 的 nlr 兜住）。
- 证据：`S2-20-boundary.jsonl` 里 `d4-tuple-chain` 修前 REJECTED（红测 `S2-20-red.jsonl` 同一条也红）、修后 PASS；边界集 23/23 三方一致。

### 失败 33（S2-20，模型）：`s216_depth` 的树深是下界，不是等号

- 条件：用 v1.29.0 解析器实测每条 payload 的真实树深（`code/s220_tree_depth.py`），与 `s216_depth.payload_depth()` 比。
- 现象：同一批用例，模型比实测少 0–2 层（例：`[[[[],1],2],3]` 模型 8、实测 10；`d4-widest` 模型 10、实测 11；全常量 payload 模型 10、实测 1）。S2-14 那条 `+1` 偏移只是当时形状组合的平均表现。
- 原因：模型只数 `bracket + testlist_comp + scalar`，解析树还会插入 `testlist_star_expr` 之类的节点，空容器/单元素容器也会多一层。
- 结论：树深上限不能拿模型的数当等号。S2-20 改用“实测合同允许的最深 payload”定上限：枚举 638 个合法形状（每层 arity ≤2、list/tuple 混合、空容器），最深实测 **11**（args 臂 `(([[[0,0],[0,0]],[[0,0],[0,0]]],), 0)`），所以 `S2_TREE_DEPTH = 11`。`s216_depth` 标定 528 行仍 0 分歧（那批形状上成立），但只作为历史标定与下界。

### 成功 11（S2-20）：边界集 23/23 三方一致，528 例全部 PASS

- 条件：新固件（树深 11 + const_object 两臂检查），边界集覆盖值深 0–4（list/tuple/混合/第 4 层空容器/单元素 tuple/纯字面量 tuple/args 第 1 与第 8 个参数/每层 64 项）与值深 5（窄链、宽链、args 侧、expect 侧）。
- 现象：`S2-20-boundary.jsonl` 23/23 `task_check = 模型 = 板子`；值深 0–4 全 PASS，值深 5 全 REJECTED（窄链停在 `S6 src exec`=value_ok，宽/深链停在 `S3 tree check`）；`S2-20-live.jsonl` 528 行 **PASS 528/528**，seq 12479–13006 唯一连续、unlogged 0，S2-14 的 48 条 REJECTED 逐条翻成 PASS。
- 结论：值深度的唯一守门人现在是 `value_ok()`；语法树深只做防爆栈（11 = 合同允许的最深 payload 的实测树深）。

