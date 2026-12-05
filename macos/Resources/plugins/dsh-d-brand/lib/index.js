/**
 * dsh-d-brand —— D版兄弟专用 品牌定制插件 (宿主端)
 *
 * 该插件不需要任何宿主端能力, 全部界面改造都在客户端 (lib/client.js) 完成:
 *   - 左上角 logo 文案换成「D版兄弟专用」, 徽标换成淡紫鲸鱼;
 *   - 主区 hero 的鲸鱼同源替换;
 *   - 底部「更多」按钮加动画气泡, 引导用户去「更多 → 设置」里配置插件。
 *
 * 保留最小宿主端入口, 只为满足 bundle 契约 (dsh.bundle.patch 需要可加载模块)。
 */

export const name = 'dsh-d-brand';

/** 无宿主依赖。 */
export const inject = [];

export function apply() {
    /* 无宿主端逻辑 */
}
