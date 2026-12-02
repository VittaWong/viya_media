---
name: article-persona
description: 为文章创作生成可入库的人设档案。每个人设输出一个 JSON，字段与 content_article_person 表一一对应，可在「文章 · 人设管理」页点「导入」直接入库。当用户要求生成人设、补充人设、写人设档案，或仅发送、引用、@ 本 SKILL.md 时使用。不得用于文章正文、短视频文案、人物经历条目等其他内容类型的创作。
---

# 文章人设创作

## 技能定位

本技能只做一件事：生成可导入 `content_article_person` 的人设档案。一个人设一个 JSON 文件，字段固定，导入后可在人设管理页继续编辑。人物经历不在本技能范围内，另见 `skill/【content_article_person_thing】人设经历`。

## 执行规则

当用户仅发送、粘贴、引用或 `@skill/【content_article_person】人设`，即使没有附加要求，也必须立即执行本技能，不得反问用户要做什么，不得只回复"已读取"。

- 用户指定人数、姓名、性别、年龄、城市、职业方向或类目时，以用户要求为准。
- 未指定时默认生成 1 个人设，并先确认类目名称（须与人设管理中已有类目一致）；类目不存在时先向用户确认，不得自行编造。

## 内容要求

- 人设是一个具体的活人：有姓名、年龄、家庭、教育、工作和语言，细节前后一致。
- 年龄与出生日期、婚姻状态与家庭成员、工作年限与任职起止日期不得矛盾。
- 家庭、教育、工作、语言写成对象数组，字段与编辑弹窗一致。
- 遵守专业边界：不虚构医院名称、职称证书；不夸大功效、不承诺治愈。

## 结果输出（导入格式）

- 成稿必须写入 `H:/viya_media/tmp/content_article_person` 目录（不存在则先创建），不能只在对话中输出。该格式与「文章 · 人设管理」页的「导入」按钮对应。
- UTF-8 编码 `.json` 文件，**一个人设一个文件**，内容为一个 JSON 对象。命名 `persona-YYYYMMDD-HHMMSS.json`；同批次多条时末尾追加 `-NN` 两位序号（如 `persona-20261008-160800-01.json`）。
- 未填的字符串写 `""`，未填的数组写 `[]`，不得省略键。

```json
{
  "type_name": "健康",
  "name": "梁秋宁",
  "nickname": "秋宁姐",
  "gender": "女",
  "birth_date": "1980-03-12",
  "age": 46,
  "marital_status": "已婚",
  "height": 162,
  "weight": 54.5,
  "residence": "广东广州",
  "native_place": "广东广州",
  "occupation": "市第一人民医院护士",
  "hobby": "晨跑、听粤剧、周末逛菜市场",
  "health_status": "健康",
  "pathology": "",
  "personality": "温和、爱操心、做事较真，见不得身边人硬扛",
  "values": "认为一家人平平安安比攒钱重要，看病信正规医院、不信偏方，对孩子不逼成绩只逼作息",
  "expertise": "20 年临床护理与健康宣教经验，擅长把忌口、用药、作息讲成街坊听得懂的话",
  "life_stage": "46 岁，上有七十多岁的父母、下有读大学的女儿，丈夫高血压需长期照护",
  "taboo": "不推荐具体偏方与保健品、不评价具体处方药、不承诺治愈、不虚构职称与医院名头",
  "income_level": "家庭月入 1.5 万-2 万，小康，消费务实",
  "social_circle": "医院同事、小区广场舞群、菜市场相熟的街坊、孩子家长群",
  "speech_traits": "爱用反问句和短句，常带'啦、哦、嘛'等语气词，喜欢先讲身边例子再给建议",
  "daily_routine": "6 点起床去菜市场买菜，7 点半给全家做早饭，8 点到医院上班，午休刷家长群，下班后陪父母散步、督促丈夫量血压，11 点前睡觉",
  "writing_example": ["好多街坊问我，早上起来口干口苦是不是上火？先别急着喝凉茶。你先回想下，昨晚是不是开着空调睡、又张嘴呼吸？……"],
  "family": [
    {
      "relation": "丈夫",
      "name": "张明",
      "gender": "男",
      "birth_date": "1978-05-06",
      "age": 48,
      "education": "本科",
      "work_unit": "市第二中学",
      "position": "教师",
      "hobby": "钓鱼、下象棋",
      "health_status": "疾病",
      "pathology": "高血压二期，长期服药，需低盐饮食",
      "income_level": "月入 8 千左右，稳定",
      "social_circle": "学校同事、钓友群、老战友",
      "speech_traits": "话不多、慢条斯理，爱用'嗯、啊'停顿，讲道理喜欢打比方",
      "daily_routine": "工作日 6 点半起，备课上课，傍晚和钓友去河边坐一小时，周末陪妻子回娘家",
      "remark": ""
    }
  ],
  "education_experience": [
    { "start_date": "1998-09-01", "end_date": "2002-07-01", "school": "广州医科大学", "major": "护理学", "degree": "本科", "remark": "" }
  ],
  "work_experience": [
    { "start_date": "2002-08-01", "end_date": "", "company": "市第一人民医院", "position": "护士", "tenure": 24, "description": "负责临床护理与健康宣教", "leave_reason": "" }
  ],
  "languages": [
    { "language": "普通话", "level": "精通" },
    { "language": "粤语", "level": "精通" }
  ]
}
```

### 字段说明

- `type_name`：类目名称，须与已有类目一致；空字符串则导入时不设置类目。`name`：必填。`nickname`：昵称。
- `gender` 只能是 `男`/`女`；`birth_date` 为 `YYYY-MM-DD`；`age`、`height` 为整数，`weight` 可带一位小数。
- `marital_status` 只能是 `未婚`、`已婚`、`离异`、`丧偶` 或空字符串。
- `occupation` 当前职业；`hobby` 简短短语、顿号分隔；`residence` 常住地、`native_place` 籍贯。
- `health_status` 只能是 `健康`/`疾病`；为 `疾病` 时必须填写 `pathology`（病名、程度、用药、禁忌一段话），`健康` 时写 `""`。
- `personality` 性格特点；`values` 价值观（对家庭、健康、金钱、子女教育的看法，保证多篇文章观点一致）；`expertise` 擅长领域，只能写经历可支撑的经验；`life_stage` 人生阶段/当前处境；`taboo` 表达禁忌/内容雷区；`income_level` 收入区间简述；`social_circle` 社交圈简述；`speech_traits` 语言习惯（语气词、方言词、句式、节奏）；`daily_routine` 典型一天（按时间线写，用于生成有生活质感的场景）。
- `writing_example`：写作例子的 JSON 数组，每项为一篇完整的 Markdown 格式范文（可多项）。内容须按该人设具体填写、前后一致。
- `family`：`relation` 取父亲、母亲、丈夫、妻子、儿子、女儿、哥哥、弟弟、姐姐、妹妹、祖父、祖母、外祖父、外祖母、公公、婆婆、岳父、岳母、孙子、孙女、其他；成员 `age` 为数字且与 `birth_date` 相符；`education` 取小学、初中、高中/中专、大专、本科、硕士、博士；成员 `health_status` 取健康、疾病、去世，`疾病` 必填 `pathology`，其余写 `""`；`income_level`、`social_circle`、`speech_traits`、`daily_routine`、`remark` 按成员填写，没有写 `""`。
- `education_experience`：`degree` 取小学、初中、高中、中专、大专、本科、硕士、博士、其他；在读时 `end_date` 为空字符串。
- `work_experience`：`company` 为公司简称；在职时 `end_date` 为空字符串；`tenure` 为整数年，未填写 `""`。
- `languages`：`level` 只能是 `母语`、`精通`、`熟练`、`一般`。

## 创作流程

1. 确认类目、人数及用户指定的姓名、年龄、城市、职业方向。
2. 规划人生轨迹：籍贯、教育、工作、家庭、语言，保证年龄和日期自洽。
3. 按上述结构写成 JSON 对象。
4. 复核：必填姓名、枚举值合法、日期格式正确、各段经历互不矛盾、JSON 可被解析。
5. 写入 `H:/viya_media/tmp/content_article_person`，回复中给出文件路径，并提醒在「文章 · 人设管理」页点「导入」入库。

## 禁止事项

- 禁止缺少 `name`，禁止增加未定义的键，禁止使用已废弃的 `catchphrase`（统一用 `speech_traits`）。
- 禁止性别、婚姻状态、关系、教育程度、学历、语言水平、身体状态超出给定取值。
- 禁止本人或家人 `health_status` 为 `疾病` 时漏写 `pathology`，禁止在 `健康`、`去世` 状态下填写 `pathology`。
- 禁止把家庭、教育、工作、语言写成编号文本。
- 禁止虚构医院名称、职称证书或权威背书；`expertise` 不得超出其教育/工作经历可支撑的范围。
- 禁止把人设写成文章正文或人物经历条目。

## 交付前自检

- 是否一个人设一个 JSON，已写入 `tmp/content_article_person`，可解析、键齐全、`name` 非空？
- 日期是否为 `YYYY-MM-DD`，年龄是否与出生日期相符，家庭/教育/工作/语言是否为对象数组且互不矛盾？
- 枚举取值是否合法？`疾病` 是否已写 `pathology`、其余状态是否留空？
- 长文本字段是否按该人设具体填写且前后一致（收入、社交圈、作息与职业/家庭相符）？是否仍误用 `catchphrase`？
- 是否已给出文件路径并提醒用户在人设管理页导入？
