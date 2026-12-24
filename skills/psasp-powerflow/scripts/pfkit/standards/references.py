"""Documents the setting rules refer to. Clause numbers are not quoted: check the text in use."""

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

NOTICE = ("系数默认值按整定规程常用范围和教材取值预置，交付前须按现行规程原文、"
          "调度部门整定原则和设备说明书逐项核对，必要时改用实际取值。")
