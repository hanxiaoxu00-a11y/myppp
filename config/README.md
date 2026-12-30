# YAML 配置指南

models.yaml 是模型选择的唯一来源。缩进用空格，冒号后留空格，# 开始注释，null 表示待填，{} 表示空映射。先填 models 下的模型 ID，再设置 roles，例如下方片段替换原 roles。键必须是 characters.yaml 的 label 或阿蒲。settings.yaml 控制历史轮数、阈值、本地服务及快照。按需在根目录 .env 填写对应 key 名的值，修改后重启。

```yaml
roles:
  塔塔: deepseek
  阿蒲: qwen
```

模型工厂先查角色再取 default_model。get_model("qwen") 直接绑定别名。未启用的供应商无需密钥，本地 Ollama 使用回环地址。params 原样交给兼容接口，按模型能力填写。失败时不会切换到另一家。切换向量空间需先另行迁移旧库。

增加 OC 时在 `characters.yaml` 注册命令和名字，在 `data/works/oc/characters.jsonl` 维护身份与故事，在 `prompts/oc_voices.json` 设置切换确认语 `hello`。将独立人设文件登记到下方的 `personas`。

## 切换人设版本

阿蒲当前试用 Persona V6.2。回退时把 `阿蒲: persona_v6_2.md` 改成 `阿蒲: persona_v6_1.md`，重启聊天。人格校准出题也读取这一配置。

把新文件放进 [prompts/](../prompts/README.md)，在 [settings.yaml](settings.yaml) 的 `personas` 下改对应角色的文件名，重启聊天即可。只填文件名，保留 `.md` 后缀。无需修改 Python、模型配置或 Milvus。

```yaml
personas:
  阿蒲: persona_v6_2.md
  烬行: jinxing.md
  度漪: duyi.md
  塔塔: tata.md
  谶: chen.md
  铃兰: linglan.md
  赛博恩: saiboen.md
  斯沃德: siwode.md
```

八个角色各用一份独立人设。键使用角色会话名，和 `models.yaml` 中的 `roles` 一致。更换某个角色的文件名不会改变共享的 `conversation.md`、个人称呼或角色模型。

## 让角色从一开始就认识你

把 [user.example.yaml](user.example.yaml) 复制为同目录的 `user.local.yaml`。已有配置只要改其中的 `nickname` 一行，重启聊天后所有角色生效。个人配置默认被 Git 忽略。

- `nickname` 是所有角色共用的昵称，随人设发给当前选择的聊天模型。留空则关闭。不会拿昵称去查知识库。
- 阿蒲单次点名的称呼和自动回复在 [settings.yaml](settings.yaml) 的 `pu_call`。整句只连喊至少两声“蒲蒲”时，根据本机 `mirror_calls` 中的呼喊单位重复你的昵称，末尾加一次 `suffix`。其他角色仍由模型参考回喊偏好。设为 `mirror_calls: {}` 可取消回喊偏好。
- `/new` 清空各角色的对话历史，保留个人配置。昵称可以跨重启使用，历史记录仍只在内存里。

[settings.yaml](settings.yaml) 的 `conversation` 描述所有角色共有的交流方式。角色自己的语气由 [人设文件](../prompts/README.md) 决定。

## 供应商接口参考

配置里的 url 是基础地址，客户端统一追加 /chat/completions。可查阅 [DeepSeek](https://api-docs.deepseek.com/)、[豆包方舟](https://www.volcengine.com/docs/82379/1298454)、[OpenAI](https://platform.openai.com/docs/api-reference/chat/create) 和 [Ollama](https://docs.ollama.com/api/openai-compatibility) 的接口说明。只支持一次性返回完整正文的模型。
