"""Documents the setting rules refer to. Clause numbers follow the 2017 text; check the copy in use."""

DLT584 = "DL/T 584-2017《3kV～110kV电网继电保护装置运行整定规程》"
GBT14285 = "GB/T 14285-2023《继电保护和安全自动装置技术规程》"
GBT15544 = "GB/T 15544.1-2023《三相交流系统短路电流计算 第1部分：电流计算》"
TEXTBOOK = "继电保护原理教材常用取值（张保会、尹项根等）"

REFERENCES = {
    "dlt584": DLT584,
    "gbt14285": GBT14285,
    "gbt15544": GBT15544,
    "textbook": TEXTBOOK,
}

NOTICE = ("整定判据以本次参数和校验表为准。标准编号与教材来源供查阅，未作项目合规认定。"
          "使用前须核对适用规程、调度整定原则、现场接线与设备说明书。")
