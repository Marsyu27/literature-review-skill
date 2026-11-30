# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（装置、参数、连接均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构装置（materials.mock.md）：进料罐 T-101 → 泵 P-101 → 反应器 R-101（H-101 加热 80 °C）→
分离器 S-101 → 产品罐 T-102 / 废料瓶 W-901；残渣回流 R-101（recycle 弧线）；
R-101 温度传感 → 控制器 C-101 → 调节 P-101（information 虚线）。步骤编号 1–4 对应正文。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 1+4：台账校验（连接方向、manifold、步骤编号），并与图稿规格交叉核对
python3 $SKILL/scripts/apparatus_ledger.py validate \
  --ledger $EX/apparatus_ledger.example.json \
  --spec $EX/route_spec.example.json --report $O/ledger_report.json

# 阶段 3：生成可编辑分层 SVG（端口、介质线型、步骤徽标、回流弧线）
python3 $SKILL/scripts/route_build.py \
  --spec $EX/route_spec.example.json \
  --out $O/route_editable.svg --warnings-out $W/svg_warnings.json

# 阶段 5：导出合规 + 真实预览
python3 $SKILL/scripts/export_check.py \
  --svg $O/route_editable.svg --out-prefix $O/route \
  --formats pdf,png --dpi 300 --font Arial --report $O/export_report.json
pdftoppm -png -r 150 -singlefile $O/route.pdf $O/preview_route
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `route_editable.svg` | 分层 SVG：8 个部件（含端口方块与端口名）、9 条连接（物料粗实线/能量橙色/信息蓝虚线）、步骤徽标 1–4、recycle 弧线 |
| `route.pdf/.png` | 由探测到的渲染器真实导出；export_report.json 记录检查项 |
| `preview_route.png` | 由 route.pdf 真实渲染的预览 |
| `ledger_report.json` | 连接方向/manifold/编号校验结果（本示例预期 valid=true） |

## 异常自测（可选）

- 把 C1 的 from_port 改成 "T101.in"（不存在的端口）→ 校验报错：端点未注册。
- 把 R101.in 的 `manifold` 删掉 → 校验报错：端口被两条连接复用未声明分流/合流。
- 把某步 seq 改成重复值 → 校验报错：编号不连续唯一。
- 在 spec 中新增一条 ledger 没有的边 → 交叉校验报"invented piping"。
