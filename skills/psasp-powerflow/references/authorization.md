# 商业软件使用授权与法律条款（专有软件，非开源）

PSASP Powerflow · Copyright © 2026 传康Kk（https://github.com/1837620622）。保留所有权利（All Rights Reserved）。

本项目原创部分为**公开展示源代码的专有商业软件（Source-Visible Proprietary Commercial Software）**，**不是开源软件**。代码在公开仓库中可见，仅用于查阅、评估与授权核对，**不授予任何安装、运行、复制、修改、分发或商业使用的默示许可**。第三方材料及依赖见[第三方声明](third-party.md)。

## 第一条　定义与知识产权归属

1. “本软件”指本技能包及对应仓库中由作者 **传康Kk** 原创的全部源代码、脚本、配置模板、MCP 接口封装、提示词规则、自动化测试、校验逻辑、报表模板及中英文文档，不包括第三方厂商软件及[第三方声明](third-party.md)所述第三方开源组件。
2. 除依法归属于第三方权利人的部分外，本软件全部著作权、专利申请权、商业秘密及其他知识产权均归作者 **传康Kk** 独家享有。任何授权仅授予非排他、不可转让、不可分许可的限定使用权，不构成任何知识产权转让。

## 第二条　书面分级授权范围

未经作者事先签发书面授权文件（载明被授权主体、授权等级、许可席位或设备数、授权期限、许可版本及唯一授权编号），**任何人不得安装、部署、运行、复制、修改、整合、封装或向第三方提供基于本软件的服务**。未收到书面授权函不视为同意。授权分为三级：

1. **个人非商业/学术研究授权**：须经书面申请核准，仅限申请者本人于约定版本与期限内从事非营利性的课程学习、学术研究、硕博论文与期刊实验核验，**严禁用于收费代做、接单盈利、对外咨询或向他人转让/共享**。
2. **商业单席位/团队内部授权**：须签署正式商业授权协议并支付对应授权费用，仅限被授权主体在约定席位数、设备范围及有效期内用于企业内部工程计算、设计咨询及商业项目分析。
3. **商业集成 / OEM / 机构培训 / 企业定制授权**：涉及平台接入、产品内嵌、多部门部署、培训机构教学打包、二次开发交付或定制化维护的，须另行签署专项商业合作协议。

## 第三条　严禁行为

除非取得作者针对具体行为签发的明确书面许可，严禁下列全部行为：

1. 未经商业授权，将本软件直接或间接用于付费代做、有偿技术咨询、商业培训、收费课程/训练营打包、转售、出租、出借、分许可、平台集成、SaaS/API 托管或任何营利性交付。
2. 移除、遮挡、篡改或伪造本软件中的版权标识、作者署名、版本号、法律声明或[第三方声明](third-party.md)中的第三方许可声明。
3. 将本软件或其衍生修改版本换名重新发布、镜像搬运、上传至第三方插件/Skill/代码交易市场，或向未获授权的第三方复制、共享、传播安装包与脚本。
4. 使用爬虫、自动化脚本、镜像服务等手段对本仓库进行批量抓取、批量下载或采集，或将本软件代码、规则、提示词及文档收录至任何语料库、训练数据集，用于机器学习或大语言模型（LLM）的训练、微调、蒸馏或评测。
5. 绕过、篡改或破坏本软件内置的单次终端确认门禁、零泄露交付拦截、文件指纹校验或第三方软件的许可校验与访问控制机制。

## 第四条　商业交付隔离义务

经书面授权从事商业项目交付的被授权方，须严格执行成果隔离义务：

1. 仅允许向终端客户交付**独立的电网工程模型、真实仿真软件原生导出的正式图纸以及计算分析报告（Word/Excel/PDF/LaTeX 等）**。
2. **严禁向终端客户交付、打包、泄露或附带本软件的 Python 源码、辅助脚本、内部配置、临时运行目录（`_psasp_tmp/`、`runs/`）或授权凭证**。每次交付前须经本软件的零泄露打包与解压复验流程。

## 第五条　第三方软件与开源材料声明

1. 本软件**不包含** PSASP（中国电力科学研究院）、DIgSILENT PowerFactory、MATPOWER、MATLAB、GNU Octave、EPRI OpenDSS、PowSyBl 等任何厂商软件本体、授权文件、加密狗、许可证密钥或商业电网工程数据，亦与上述软件厂商不存在任何官方隶属、合作背书或认证关系。使用者须自行依法取得目标软件合法正版许可及合法工程数据授权。
2. 本软件引用的第三方开源字段资料、运行时依赖库（如 `openpyxl`、`mcp`、`Pillow`、`pypowsybl` 等）及样例矢量图遵循其各自的原始开源许可（MIT、EPL-2.0、HPND 等），不因本协议而改变。完整清单与许可原文见[第三方声明](third-party.md)。

## 第六条　免责声明与工程安全红线

1. 本软件按**“现状（AS IS）”**及**“现有可用”**基础提供，在适用法律允许的最大范围内，作者不作任何明示或默示的适销性、特定用途适用性、绝对无缺陷或不侵权担保。
2. 本软件输出的计算核对结果、分析报告、整定计算书及导图均严格限于给定输入数据、模型参数与计算假设。**严禁未经注册电气工程师或具备相应资质的专业人员独立复核，直接将本软件输出用于实际电网调度运行、继电保护实装定值下发、设备投运或其他安全关键型工程决策**。
3. 在适用法律允许的最大范围内，作者不对因使用或无法使用本软件导致的任何间接损失、附带损失、利润损失、业务中断、数据丢失、设备损坏或电网事故承担赔偿责任。如另有已签署的书面商业授权合同，赔偿责任上限以该合同对应授权周期内实际已支付的授权费用为限，但法律规定不得免除的责任除外。

## 第七条　违约责任与侵权追责

任何未经授权的安装、运行、复制、传播、抓取、换名发布、商用接单，以及超范围、超席位、超期限使用或违反客户交付隔离义务的行为，均构成对本协议的根本违约及对作者著作权的侵权。一旦发生上述违约或侵权行为：

1. 该方原获授的全部许可立即自动终止，无须另行通知；违约方须立即停止一切使用、对外服务与分发行为，并彻底销毁所持有的本软件全部副本及衍生文件。
2. 作者保留依法采取证据保全/公证取证、向 GitHub 及相关代码托管/电商/接单平台提交侵权投诉与下架通知、要求停止侵害、消除影响、赔礼道歉、按商业授权标准主张赔偿（或法定赔偿），以及追偿律师费、公证费、调查取证费等合理维权支出的权利。

## 第八条　授权终止与条款存续

被授权方违反本协议任一条款且未能及时纠偏，或授权期限届满未续签的，本协议项下授权即时终止。协议终止后，被授权方须停止使用并销毁全部副本；但**知识产权归属、禁止行为、客户交付隔离、第三方权利声明、免责声明、违约责任及适用法律与争议解决条款**继续有效。

## 第九条　法定例外与平台条款

本协议任何限制均不影响适用法律强制规定明确允许且不得以合同排除的行为（如法定合理使用），亦不影响 GitHub 服务条款对公开仓库授予的平台内浏览、Star 与 Fork 等机制（但明确声明：平台内 Fork 仅属平台托管机制，**不构成**安装、运行、修改、二次分发或商业使用的许可），也不限制第三方权利人按原许可授予的权利。公开仓库无法从技术上完全阻止第三方读取或抓取，但技术可见性不改变本协议的法律约束力。

## 第十条　适用法律、争议解决与授权联系

1. 本协议的订立、效力、解释、履行及争议解决均适用**中华人民共和国法律**（不含冲突法规则）。
2. 因本协议引起的或与本协议有关的任何争议，双方应先友好协商；协商不成的，任一方均可向**作者所在地有管辖权的人民法院**提起诉讼。
3. **申请个人学术或商业授权**：请联系作者 **传康Kk**（https://github.com/1837620622），并注明被授权主体全称、申请授权等级、席位数/节点数、具体用途、使用期限及目标版本号。**未取得作者签发的正式书面授权函前，任何沟通均不视为授权成立。**

---

### English Legal Summary

PSASP Powerflow is **source-visible proprietary commercial software** owned by **ChuanKang Kk** (Copyright © 2026). All rights are reserved for original work. It is **not open source**. Public visibility does not grant any implied license to install, execute, copy, modify, redistribute, integrate, or commercially exploit this software. Written tiered authorization is required prior to any use (Academic/Personal Non-Commercial, Commercial Single-Seat/Team Internal, or Commercial OEM/Integration/Training). Unauthorized commercial work, removal of notices, repackaging, crawling, bulk collection, dataset inclusion, and AI/LLM training or fine-tuning are strictly prohibited. Commercial licensees must isolate customer deliverables and must not deliver source code or internal scripts. No vendor software (including PSASP), licenses, dongles, or commercial grid data are included; third-party materials remain governed by their own licenses (see `third-party.md`). Provided "AS IS" without warranty; outputs must not be used directly for real-world grid dispatch, live relay protection settings, or safety-critical decisions without independent review by licensed professionals. Violations automatically terminate any grant and may lead to notarized evidence collection, platform takedowns, civil litigation, and recovery of damages and reasonable enforcement costs. Governed by the laws of the People's Republic of China, with exclusive jurisdiction in the competent courts at the author's domicile. Mandatory statutory exceptions and GitHub platform viewing/forking rights are preserved (forking does not grant execution or redistribution rights). In the event of any discrepancy between the Chinese and English texts, **the Chinese text shall prevail**.
