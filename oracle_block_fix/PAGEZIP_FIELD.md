# 从压缩聚簇叶页导出一个外置字段

在 oracle_block_fix 下执行。构建使用 Python 标准库，运行需要 Python 3 和可由 ctypes 加载的系统 zlib。只需把生成的 field.pyz 带到恢复环境。请在静态副本上运行。

```sh
python3 build_pagezip_field.py field.pyz
python3 -I field.pyz recovered.bin primary.ibd replica.ibd \
  --size 1024 --logical 16384 --leaf 7 --index 1234 --offset 176 --group 2 \
  --sha256 54bac481683ef737529d2767325a31b11bfcdcfa3980500c9fae4e7a2cb31c47
```

示例参数来自测试。size 和 logical 分别为物理和逻辑页字节数。第一份镜像决定聚簇索引 ID、页号、记录体在页内的偏移及零起算的物理字段组（含系统组）。这些坐标需要事先知道。其余镜像只提供外置数据。可传 1 至 8 份同表空间镜像，外置数据上限 16 MiB。必须提供独立取得的完整字段 SHA-256，包含行内前缀。目标文件须不存在，目标目录须支持硬链接。

回放后拒绝删除标记和缺失字段。多副本按相同索引布局组合分片，最多尝试 4096 种组合，累计候选数据上限 128 MiB。标准输出 JSON 的 replay 为按操作排列的堆号，external_ranges 的偏移相对外置部分，source 为零起算的输入序号。read_pages 含尝试读取的页面，未必全部参与最终输出。结果仅证明指定字段字节相符，不证明 MVCC 可见性或整表完整性。

## 复现与验收

```sh
python3 -m unittest discover -s tests -p test_pagezip_field.py -v
```

tests/pagezip_field_evidence.json 记录一次隔离运行。构造页中堆尾保留 3 字节，堆号 3 新增后再次覆盖。页 5 的索引链经过 8 和 9，三个分片共用页 6。第一份镜像的首段和第二份的尾段均能解压但内容错误。按来源 1、0、0 选段后拼接前缀 XY，导出 XYonemiddleend。真实 MySQL 版本验收仍需用带非空日志的实际压缩表镜像，比较源端保存的原始字段字节与导出文件，并核对目标堆号、索引页和分片来源。
