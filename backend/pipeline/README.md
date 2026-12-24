# 离线数据管线

dataset.py 按日解析并在全局去重，knowledge.py 审核并复用长帖切片，works.py 仅生成白名单摘要。cache.Manifest 保存版本化内容指纹，sync.py 先检查所有旧主键再补缺失记录。hua.py 为历史一次性清洗，默认只预览。通过 scripts 下同名命令启动。切片规则变更时升级清单版本，旧库冲突必须单独核对。

photos.py 扫描图片和存档，复用 dataset.parse_day 提取原始分块。相册数据库在同一事务中替换文件与关联索引。
