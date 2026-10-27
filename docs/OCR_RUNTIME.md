# 本地 OCR 运行环境

康复知识库扫描识别使用独立安装于康复 bench 的 Tesseract 5.5.3，源码固定在 [上游 5.5.3 发布版](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.3) 的提交 `db0ec62f81b0737fbbe184d8fea40af5738f8eef`。简体中文及英文模型来自 Ubuntu 24.04 的 `tesseract-ocr-chi-sim` 和 `tesseract-ocr-eng` 1:4.1.0-2；Leptonica 来自 Ubuntu 24.04 `liblept5` 1.82.0-3build4。运行目录保留各组件许可证和文件摘要，不替换系统全局程序。

本版本运行包 SHA-256：`bb0be5d19c9762f1900066fc56d3d5d82bf1962d0de930e7da73ef679037b630`。默认路径为康复 bench 的 `opt/rehab-ocr/5.5.3`，服务器管理员可通过站点配置 `rehab_ocr_runtime` 指向另一个可信的绝对路径；普通用户不能通过页面提交程序或模型路径。未配置或组件缺失时功能停用并明确提示。

PDF 由本机 `pdfinfo` 和 `pdftoppm` 处理；Tesseract 使用本地模型，不发送资料到模型或外部服务。所选页须有明确的提取和使用授权；识别结果不构成临床事实，也不自动发布。
