# 第三方许可及来源

本项目的专有使用条件仅适用于作者有权许可的部分。外部软件、协议和第三方材料的权利不转移。安装包不附带 PSASP、验证码、许可文件或其他厂商二进制程序。

## PSASP Course Toolkit

[CodexNewty/psasp-course-toolkit](https://github.com/CodexNewty/psasp-course-toolkit) 的离线固定记录字段资料用于整理 `assets/psasp-741-schema.json`。该字段表保留其上游 MIT 许可。

```text
MIT License

Copyright (c) 2026 psasp-course-toolkit contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## PyPSASP

[liu2bao/PyPSASP](https://github.com/liu2bao/PyPSASP) 为 LF 输入输出字段核对提供了参考。本项目独立编写适配逻辑。随附上游许可原文以保留其声明。

```text
Copyright (c) 2018 The Python Packaging Authority

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 运行环境与原生图

[openpyxl](https://pypi.org/project/openpyxl/) 与 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 由使用者安装。MATPOWER、GNU Octave、MATLAB、EPRI OpenDSS、pywin32 与 PowSyBl 按需要单独配置。发布包不含这些程序及其安装包。

仓库 docs/media/ieee14-vl4.svg 由 [PyPowSyBl](https://github.com/powsybl/pypowsybl) 1.16.1 调用 [PowSyBl Diagram](https://github.com/powsybl/powsybl-diagram) 在 IEEE 14 节点网络上导出。原始图及内嵌样式保留上游署名和许可，相关部分遵循 [EPL-2.0](https://www.eclipse.org/legal/epl-2.0/)。配套 JSON 标明计算引擎、算例与图文件摘要。

[Pillow](https://python-pillow.github.io/) 用于只读校验原始位图，遵循其 [HPND 许可](https://github.com/python-pillow/Pillow/blob/main/LICENSE)。[PyPowSyBl 1.16.1](https://pypi.org/project/pypowsybl/1.16.1/) 为选装依赖。安装器从配置的包源获取依赖，发行包不包含上述库的副本。

仓库中 `docs/media/ieee14-s1-s3.svg` 和同名 JSON 由 PowSyBl Diagram 通过 PyPowSyBl 1.16.1 多站单线图接口直接导出。图形、样式和元数据保留上游权利声明，适用同一份 EPL-2.0 许可。
