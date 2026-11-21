# 给 Codex 的画图任务 prompt（可整段粘贴）

> 用法：把下面 **「=== 粘贴开始 ===」到「=== 粘贴结束 ===」** 之间的整段内容粘给 Codex
> （Cursor/Codex CLI/其他 agent 都一样）。它会按顺序生成 10 张表情图并落到指定目录。
> 生成完后把目录告诉我，我做去背 + 转码 + 写 SD。

---

=== 粘贴开始 ===

# 任务：为「鲸鱼娘」桌宠生成 10 张表情立绘

请使用你的**图片生成工具**（如 `gpt-image-1` / 图像生成 API）生成 10 张 PNG，保存到仓库目录：

```
tools/emoji-src/
```

文件名严格如下（全部小写）：
`idle_1.png` `idle_2.png` `listen.png` `think.png` `speak_1.png` `speak_2.png` `happy.png` `touch.png` `sleep.png` `error.png`

## 通用要求（每张都适用）

- **尺寸**：512×512 优先（设备角色区只有 240×240，2 倍超采样足够）；若模型只支持 1024×1024 就用 1024，我会缩小；PNG、1:1
- **背景**：优先用「透明背景」；若工具不支持透明，则用**纯洋红 `#FF00FF`** 平涂（不要绿色、不要棋盘格、不要渐变）
- **构图**：角色居中，占画面高度约 70%，正面全身，站姿基线对齐、比例一致
- **风格**：2D 平涂动漫插画，粗描边（`#10182E`，约 3px），**无阴影、无渐变（头发除外）、无地面、无倒影、无文字、无水印、无边框、不要第二个角色**
- **参考图**：如果支持参考图（image reference / image edit），务必使用仓库里的 `tools/ref-main-character.png`
- 10 张必须是**同一角色、同一机位、同一大小**，只有表情与姿态变化

## 角色设定（写进每个 prompt）

```
A cute chibi anime girl mascot named "DaFeiYu" (whale girl), half-body (head to waist, legs out of frame), about 2.5 heads tall,
big head and tiny body.
Long wavy hair with a blue gradient (#3A4A9E roots → #5B79D6 tips),
white lace headband with a small blue ribbon bow on one side,
two small pale-blue whale-fin ornaments at the sides of the head (not animal ears),
large round blue eyes (#4C7FE0) with dark navy outline and one tiny white highlight,
small pink blush on both cheeks (#F2A0B8),
navy-blue dress (#1E2A5A) with white lace frills, a white apron with a tiny whale emblem,
(legs and shoes are OUT of frame - half-body crop only, from head to waist).
Flat 2D anime style, thick dark navy outlines, no shading, no texture.
```

## 每张的具体差异（追加在上面的角色设定之后）

| 文件 | 追加的 prompt |
|---|---|
| `idle_1.png` | Idle. Eyes open normally, calm tiny smile, mouth closed, arms hanging down, shoulders relaxed, upper body upright. |
| `idle_2.png` | Same as idle_1, but body slightly squashed vertically by ~4% and hair tips swaying to one side (one frame of a breathing loop). Keep identical position and scale. |
| `listen.png` | Attentive. Eyes wider than usual, mouth slightly open in a small "o", head tilted ~8° to one side, one hand raised near the ear, other arm down. |
| `think.png` | Thinking. Eyes looking up and to the side, mouth a small wavy line, one index finger touching the chin, head slightly tilted, three small dark-blue round dots floating above the head. |
| `speak_1.png` | Speaking. Mouth closed in a small smile, eyes open normally, arms relaxed, same pose as idle_1. |
| `speak_2.png` | Speaking. Mouth open as a small rounded oval, identical to speak_1 except the mouth. |
| `happy.png` | Very happy. Eyes closed as upward crescents "^ ^", mouth open in a big smile, stronger blush, both arms raised up, slight bounce, hair tips lifted. |
| `touch.png` | Startled. Eyes very wide with small pupils, mouth a tiny "o", much stronger blush, body tilted ~6° to one side, arms slightly raised. |
| `sleep.png` | Sleeping. Eyes closed as soft downward curves, mouth closed small, head lowered, arms relaxed, body slightly squashed, three small "Z"-shaped bubbles above the head (simple shapes, not text). |
| `error.png` | Confused / dizzy. Eyes replaced by small swirl spirals, mouth a small wavy line, one light-blue sweat drop on the side of the head, shoulders slumped, head tilted down slightly. |

## 负向提示（negative prompt，若工具支持）

```
photorealistic, 3D render, realistic human proportions, adult woman, male,
gradient shading, cel shading with shadows, drop shadow, ground plane,
text, letters, watermark, border, frame, multiple characters,
cat ears, fox tail, animal fur body, green background, transparent checkerboard,
cropped, off-center, different outfit, different hair color, extra limbs
```

## 完成后请自检并报告

1. 10 个文件是否都存在、尺寸是否统一（512×512 或 1024×1024）、都是 PNG
2. 背景是否为透明或纯洋红（不允许其他颜色）
3. 是否有任何文字/水印/多余角色（必须没有）
4. 10 张角色是否同一形象、同一比例（列出你观察到的差异）
5. 如果某张生成失败或明显跑偏，**重试一次**；仍不行就在报告里标注该文件

不要修改仓库里任何其他文件。

=== 粘贴结束 ===

---

## 附：如果你想自己再调

- **一致性不够**：改用"一次生成 4×3 sprite sheet"的 prompt（在 `emoji-prompts.md` §4），我切图。
- **背景去不干净**：让 Codex 用纯洋红而不是白色/绿色（角色有白围裙，绿幕也会串色）。
- **不想让 Codex 画**：直接把 `docs-impl/emoji-prompts.md` 的 Style Block + 单帧 prompt 贴到任意文生图网页，效果一样。
---

## v3 补帧（2026-11-20）：**局部编辑**，不要重新生成

> 实测教训：10 张图是独立生成的，**任意两帧的角色位置/大小都不一致**（idle_1 头心在包围盒 50%，idle_2 在 44%），
> 拼在一起播放会左右跳。所以补帧必须用**图生图/局部编辑**，以现有图为底，只改指定区域。

### 需要补的只有 2 张

| 输出文件 | 底图 | 只改什么 |
|---|---|---|
| `tools/emoji-src/idle_2.png` | `tools/emoji-src/idle_1.png` | **只把眼睛改成闭眼**（向下弧线），其余像素完全不变 |
| `tools/emoji-src/speak_2.png` | `tools/emoji-src/idle_1.png` | **只把嘴改成张开的小椭圆**，其余像素完全不变 |

### 要求（写进 prompt）

```
Use image editing on the provided base image. Do NOT regenerate the character.
Keep EVERYTHING identical: same canvas (512x512), same transparent background,
same character, same pose, same position, same scale, same colors, same outline.
Change ONLY the specified small region. All other pixels must stay the same.
```

### 为什么不用给每个状态都补帧

`listen / think / happy / touch / sleep / error` 是**互斥状态**，切换时整张换掉，位置差异看不出来；
只有 **idle（眨眼）** 和 **speak（嘴动）** 是"同一状态内循环"，才需要帧间对齐。
呼吸/弹跳已经由固件用缩放动画做了，不需要素材。