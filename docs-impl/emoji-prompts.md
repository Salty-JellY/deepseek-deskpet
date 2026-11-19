# 鲸鱼娘表情素材 · GPT-image 生成 prompt 清单

> 角色：**鲸鱼娘（DaFeiYu / DS鲸鱼娘）** —— 见 `02-ui-spec.md` §6
> 风格参考图：`tools/ref-main-character.png`（来自 `PC2005-cloud/dsh-pet` 主形象三视图）
> 生成后我这边做：去背 → 240×240 半身 → QOI/RGB565A8 → `/sdcard/pet/<state>/`

---

## 0. 怎么用

1. 打开 GPT-image，**上传 `tools/ref-main-character.png` 作为参考图**
2. 每张用「**Style Block + 单个 Frame**」拼成一段 prompt
3. 统一要求：**1:1、512×512 优先**（模型只支持 1024 时用 1024，我会缩小）、**纯洋红 `#FF00FF` 背景**（方便我去背）
4. 命名 `idle_1.png`、`idle_2.png` … 放到 `tools/emoji-src/` 或 `.dsh-drop/`

> 关键：10 张必须**同一角色、同一机位、同一比例**，只有表情和姿态变化。
> 每次都要带完整 Style Block，不要"再来一张"式追加。

---

## 1. Style Block（每张都要带）

```
A cute chibi anime girl mascot named DaFeiYu, "whale girl", HALF-BODY portrait
(head down to the waist only, legs and feet are OUT of frame),
big head, small shoulders, cute chibi proportions.

Character design (match the attached reference image):
- long wavy hair with a blue gradient (darker #3A4A9E at the roots to lighter #5B79D6 at the tips)
- white lace headband with a small blue ribbon bow on the side
- two small pale-blue fin-shaped ornaments at the sides of the head (whale fins, not animal ears)
- large round blue eyes (#4C7FE0) with dark navy outline and one tiny white highlight
- small pink blush on both cheeks (#F2A0B8)
- navy-blue dress (#1E2A5A) with white lace frills, a white apron with a tiny whale emblem on it
- (legs and shoes are not visible in this half-body crop)

Art style:
- flat 2D anime illustration, clean vector-like shapes
- thick dark navy outlines (#10182E), about 3px
- NO gradients on the body/skin, only the hair may have a soft two-tone gradient
- NO shading, NO texture, NO drop shadow, NO reflections

Composition:
- character centered, the half-body fills about 90% of the image height, head near the top edge, waist cut at the bottom edge
- facing the viewer, front view, upper body only
- plain solid magenta background #FF00FF, completely flat
- square 1:1, 512x512 (or 1024x1024 if the model requires it)
- NO text, NO watermark, NO border, NO frame, NO extra objects, NO second character
```

## 2. 十张 Frame prompt（追加在 Style Block 后）

### 2.1 idle_1 —— 待机
```
Expression: idle. Eyes open normally, calm tiny smile, mouth closed.
Pose: arms hanging down naturally, shoulders relaxed, upper body upright.
```

### 2.2 idle_2 —— 待机呼吸（与 idle_1 交替做呼吸感）
```
Expression: same as idle. Eyes open, tiny smile.
Pose: same as idle, but the upper body slightly squashed vertically by about 4%
and hair tips swaying a little to one side, as one frame of a breathing loop.
Keep identical position and scale.
```

### 2.3 listen —— 聆听中
```
Expression: attentive and listening. Eyes opened wider than usual,
mouth slightly open in a small "o", head tilted about 8 degrees to one side.
Pose: one hand raised near the ear as if listening, other arm down.
```

### 2.4 think —— 思考中
```
Expression: thinking. Eyes looking up and to the side, mouth a small wavy line.
Pose: one index finger touching the chin, head slightly tilted.
Three small dark-blue round dots floating above her head.
```

### 2.5 speak_1 —— 说话（闭嘴帧）
```
Expression: speaking, mouth closed in a small smile, eyes open normally.
Pose: same upper-body pose as idle_1, arms relaxed.
```

### 2.6 speak_2 —— 说话（张嘴帧，与 speak_1 交替）
```
Expression: speaking, mouth open as a small rounded oval, eyes open normally.
Pose: identical to speak_1, only the mouth changes.
```

### 2.7 happy —— 开心
```
Expression: very happy. Eyes closed as happy upward crescents "^ ^",
mouth open in a big smile, blush stronger.
Pose: both arms raised up cheerfully, slight bounce, hair tips lifted (upper body only).
```

### 2.8 touch —— 被触摸（惊讶）
```
Expression: startled. Eyes very wide with small pupils, mouth a tiny "o",
blush much stronger.
Pose: body tilted about 6 degrees to one side, arms slightly raised in surprise.
```

### 2.9 sleep —— 睡觉
```
Expression: sleeping. Eyes closed as soft downward curves, mouth closed small.
Pose: head lowered / chin down, arms relaxed, shoulders slightly hunched.
Three small "Z"-shaped bubbles rising above her head (simple shapes, not text).
```

### 2.10 error —— 出错（网络/识别失败）
```
Expression: confused / dizzy. Eyes replaced by small swirl spirals,
mouth a small wavy line, one light-blue sweat drop on the side of her head.
Pose: shoulders slumped, head tilted down slightly.
```

---

## 3. 负向提示（Negative）

```
photorealistic, 3D render, realistic human proportions, adult woman, male,
gradient shading, cel shading with shadows, drop shadow, ground plane,
text, letters, watermark, border, frame, multiple characters,
animal girl with full fur, cat ears, fox tail,
green screen, transparent checkerboard, cropped, off-center,
different outfit, different hair color, extra limbs
```

## 4. 备选：一次生成 sprite sheet

```
A 4x3 grid sprite sheet on solid magenta #FF00FF background.
Same chibi whale girl, identical size, identical camera, identical baseline in every cell,
only expression and pose change. Reading order:
1 idle_1, 2 idle_2, 3 listen, 4 think, 5 speak_1, 6 speak_2,
7 happy, 8 touch, 9 sleep, 10 error, 11 empty, 12 empty.
Flat 2D anime style, thick dark navy outlines, exact colors as specified.
Square 1024x1024 (or 1536x1536 if supported), no text, no labels, no grid lines.
```

## 5. 交付与后处理（我负责）

| 步骤 | 说明 |
|---|---|
| 1 | 洋红背景 → 透明（色距容差抠图，保留描边） |
| 2 | 统一裁切到角色包围盒 → 等比缩放 → 居中到 **240×240** 画布（半身构图优先保留头部与上半身） |
| 3 | 转 **QOI**（目标 ≤80KB/帧；超了先降 4bpp 或缩到 200×200） |
| 4 | 放 `/sdcard/pet/<state>/pack.bin` + `index.json`（ADR-006 格式） |
| 5 | 固件侧：SD → PSRAM 热缓存 → `lv_anim` 12~15fps 换帧 |

> 体积参考：240×240 RGB565A8 ≈ 169KB/帧，QOI 后目标 ≤80KB；10 帧 ≈ 0.8MB，SD 与 PSRAM 都无压力。
> 许可：角色来自 `dsh-pet`（MIT + 角色素材非商用）与 `dsh-dafeiyu-hd`（CC BY-NC-SA 4.0），**自用可以，公开发布需重新授权**。
