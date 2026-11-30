# 生物实体命名规范（pathway_ledger.py 校验依据）

命名规范只用于**规范材料中已有实体的书写**，绝不用于补造材料没有的实体。

## 基因 vs 蛋白

| 实体 | 人源（human） | 小鼠（mouse） | 图面排版 |
|-|-|-|-|
| 基因 | 全大写（EGFR、TP53） | 首字母大写（Egfr、Trp53） | **斜体**（spec 中 `entity_class: gene` 自动斜体） |
| 蛋白 | 全大写正体（EGFR、p53） | 全大写或首字母大写正体 | 正体 |
| RNA | 按材料书写 | 按材料书写 | 斜体（惯例） |

- 同一名字的基因与蛋白必须登记为**两个实体**（entity_class 不同），图中通过斜体区分；
  校验器发现同名基因/蛋白时提醒，禁止合并。
- 物种前缀按材料（如 hEGFR、mmTrp53）；材料无前缀就不加。

## 复合物与家族

- 复合物写明成员：`A:B`（如 CyclinD1:CDK4）或材料给的名字；entity_class=complex。
- 家族 vs 成员：材料说"MAPK family"就画家族节点并标注 family；不替材料断定具体成员。

## 同义名与旧名

- `aliases[]` 登记同义名/旧名（如 p53 ↔ TP53 蛋白别名）；两个实体共享同一别名时校验器警告，
  必须在图注或台账中消歧后再画。
- 图中标签用材料中的主名；别名放 `sublabel` 或图注。

## 实体 ID 与来源

- 每个实体登记来源定位（文件/页/摘录）；材料给了数据库 ID（HGNC、UniProt、CHEBI）就照抄到
  `external_id`，不给就不编。

## 区室

- 区室（compartment）名称规范化：extracellular / membrane / cytosol / nucleus / mitochondria /
  ER / Golgi / lysosome；材料的区室说法映射到该词表，映射关系记在台账。
