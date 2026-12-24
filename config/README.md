# YAML 配置指南

models.yaml 是模型选择的唯一来源。缩进用空格，冒号后留空格，# 开始注释，null 表示待填，{} 表示空映射。先填 models 下的模型 ID，再设置 roles，例如下方片段替换原 roles。键必须是 characters.yaml 的 label 或阿蒲。settings.yaml 控制历史轮数、阈值、本地服务及快照。按需在根目录 .env 填写对应 key 名的值，修改后重启。

```yaml
roles:
  塔塔: deepseek
  阿蒲: qwen
```

模型工厂先查角色再取 default_model。get_model("qwen") 直接绑定别名。未启用的供应商无需密钥，本地 Ollama 使用回环地址。params 原样交给兼容接口，按模型能力填写。失败时不会切换到另一家。切换向量空间需先另行迁移旧库。

增加角色时同步维护 characters.yaml、data/works/oc/characters.jsonl 的身份与故事，以及 prompts/oc_voices.json 的 hello 和 voice。使用小写英文字母命令，避免重复名字。


## 供应商接口参考

配置里的 url 是基础地址，客户端统一追加 /chat/completions。可查阅 [DeepSeek](https://api-docs.deepseek.com/)、[豆包方舟](https://www.volcengine.com/docs/82379/1298454)、[OpenAI](https://platform.openai.com/docs/api-reference/chat/create) 和 [Ollama](https://docs.ollama.com/api/openai-compatibility) 的接口说明。只支持一次性返回完整正文的模型。
