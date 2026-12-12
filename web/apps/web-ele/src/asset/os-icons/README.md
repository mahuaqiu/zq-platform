# 设备类型图标

设备列表、升级管理、配置下发页「机器类型 / 设备类型」列使用的小图标，由 `views/env-machine/modules/DeviceTypeLabel.vue` 引用。商标归各自公司所有，这里仅用于标识设备系统。

| 文件 | 用于 | 来源 | 说明 |
| --- | --- | --- | --- |
| `windows.svg` | windows | Iconify 图标集 `logos`（CC0）：`microsoft-windows-icon` | 微软四格窗标志，`#0078D4` |
| `apple.svg` | mac、ios | Iconify 图标集 `logos`（CC0）：`apple` | Apple 标志 |
| `android.svg` | android | Iconify 图标集 `logos`（CC0）：`android-icon` | Android 机器人头像，`#34A853` |
| `harmonyos.svg` | harmony_mobile、harmony_pc | 按项目方提供的宣传图重绘 | 见下 |
| `linux.svg` | linux | Iconify 图标集 `logos`（CC0）：`linux-tux` | Tux 企鹅，渐变与模糊滤镜为原图自带 |

## 鸿蒙图标

鸿蒙官方只有「HMOS」四个字母组成的标志，缩小到 16px 后无法辨认，所以 `harmonyos.svg` 没有现成图标可用，是照项目方提供的宣传图重绘的：一个粗边的圆环立在一条横向光带上。圆环的外半径、边宽、底部截断位置都量自原图（126.8 : 38.4 : 19.5），只露出比半圆多一点的一段。

原图是白环配黑底，直接放进白底表格看不清，这里改用品牌色 `#0A59F7`（华为 HarmonyOS 设计规范「色彩」中的品牌色）；脚下的光带对应原图里的地平线光晕，颜色用 `#4E8FFF`，两端渐隐。

想换回原图的白环配色或去掉光带，改这一个文件即可，页面不用动。

## 文件处理

`logos` 图标集的四个文件只去掉了下载文件根节点上的 `width`、`height` 属性，尺寸交给页面 CSS 控制，图形数据未改动。

替换或新增图标时保持根节点只有 `xmlns` 与 `viewBox`，并确认文件里没有脚本、事件属性或外部链接。

## 许可

`logos` 图标集：CC0 1.0，可自由使用，无需署名。
