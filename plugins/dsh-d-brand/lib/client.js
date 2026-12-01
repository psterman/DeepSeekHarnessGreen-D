// DeepSeek Harness 插件 (客户端): dsh-d-brand —— D版兄弟专用 品牌与引导定制
// 功能:
//   1. 左上角 logo: 品牌名改为「D版兄弟专用」, 徽标换成淡紫鲸鱼;
//   2. 主区 hero 大徽标同源替换为淡紫鲸鱼;
//   3. 底部「更多」按钮加动画气泡, 引导用户走「更多 → 设置 → 插件配置」;
//   4. 点击「更多」后, 菜单里的「设置」项闪烁高亮一次, 用户点过设置后不再打扰;
//   5. 2026-12-01 v17 需求③: 「第2步·选择识图模型」引导的「下一步」在上游插件内部恒为禁用,
//      客户端无法修复, 改为彻底去掉该引导: 弹窗一出现就自动静默跳过(点「结束引导」+ 兜底隐藏);
//   6. 2026-11-30 v13 需求⑥: 首次进入模型接入相关界面时, 在弹窗顶部加醒目提示条,
//      直接引导用户在当前页面完成模型接入, 不要再去「模型」选项里找。
// 加载器契约格式 (window.__ModuleLoader__.load), 与官方客户端插件一致。

window.__ModuleLoader__.load({
    id: "dsh-d-brand",
    factory: function (require) {
        var module = { exports: {} };
        var exports = module.exports;

        exports.inject = [];

        // ---- 资源: 新版品牌图标 (浅紫渐变圆角方底 + 蓝鲸), 内联 PNG, 不依赖网络 ----
        // 2026-11-30 需求(第三轮): 全部图标统一为「四角透明 + #EEE1FE→#CBAEF7 圆角方底 + #4D6BFE 蓝鲸」。
        // 说明: 与 exe / ico / 安装包图标同一份源图 (512px 缩放至 128px), 各处品牌图形完全一致;
        //       浅紫方底在亮色与暗色背景上都清晰可读, 暗色下再叠加一层柔光。
        var BRAND_MARK = "data:image/png;base64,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";
        var WHALE_SVG = BRAND_MARK;
        var WHALE_SVG_DARK = BRAND_MARK;
        var BRAND_TEXT = "D版兄弟专用";
        var TIP_FLAG = "dsh_dbrand_tip_seen_v1";
        var TIP_TEXT = "插件都在这儿 → 更多 ▸ 设置 ▸ 插件配置";

        // ---- 1) 样式注入 ----
        var CSS = [
            /* 侧边栏品牌名: 隐藏原生 svg 字标, 换成「D版兄弟专用」 */
            '[data-slot="sidebar.brand.name"] svg{display:none !important;}',
            '[data-slot="sidebar.brand.name"]::after{',
            '  content:"' + BRAND_TEXT + '";',
            '  font-size:13px;font-weight:700;letter-spacing:.5px;',
            '  color:var(--dsw-alias-label-primary,#f2f4f8);',
            '  white-space:nowrap;',
            '}',
            /* 侧边栏徽标 + 主区 hero 徽标: 换成淡紫鲸鱼 */
            '[data-slot="sidebar.brand.mark"] svg{display:none !important;}',
            '[data-slot="sidebar.brand.mark"]::before{',
            '  content:"";display:block;width:20px;height:20px;',
            '  background:url("' + WHALE_SVG + '") center/contain no-repeat;',
            '}',
            '[data-slot="conversation.hero.brand.mark"] svg{display:none !important;}',
            '[data-slot="conversation.hero.brand.mark"]::before{',
            '  content:"";display:block;width:48px;height:48px;margin:0 auto;',
            '  background:url("' + WHALE_SVG + '") center/contain no-repeat;',
            '}',
            /* 底部「更多」按钮: 呼吸光晕 */
            '.dsh-dbrand-pulse{',
            '  position:relative;',
            '  animation:dshDbrandPulse 1.8s ease-in-out infinite;',
            '  border-radius:10px;',
            '}',
            '@keyframes dshDbrandPulse{',
            '  0%,100%{box-shadow:0 0 0 0 rgba(155,120,240,0);}',
            '  50%{box-shadow:0 0 0 3px rgba(155,120,240,.55);}',
            '}',
            /* 气泡提示 */
            '.dsh-dbrand-tip{',
            '  position:fixed;z-index:2147483000;',
            '  padding:6px 10px;border-radius:8px;',
            '  font-size:12px;line-height:1.4;font-weight:600;',
            '  color:#241d38;white-space:nowrap;pointer-events:none;',
            '  background:linear-gradient(135deg,#d9c8ff 0%,#b79bf5 100%);',
            '  box-shadow:0 6px 18px rgba(120,80,220,.45);',
            '  animation:dshDbrandFloat 1.6s ease-in-out infinite;',
            '}',
            '@keyframes dshDbrandFloat{',
            '  0%,100%{transform:translateY(0);}',
            '  50%{transform:translateY(-5px);}',
            '}',
            /* 菜单里「设置」项: 闪烁高亮 */
            '.dsh-dbrand-flash{',
            '  animation:dshDbrandFlash 1s ease-in-out 3;',
            '  outline:2px solid #b79bf5;outline-offset:-2px;border-radius:6px;',
            '}',
            '@keyframes dshDbrandFlash{',
            '  0%,100%{background-color:rgba(183,155,245,0);}',
            '  50%{background-color:rgba(183,155,245,.35);}',
            '}',
                    /* 2026-11-30 需求: 暗色模式可读性 —— 换亮紫配色并加紫色光晕 */
            '@media (prefers-color-scheme: dark){',
            '  [data-slot="sidebar.brand.mark"]::before,',
            '  [data-slot="conversation.hero.brand.mark"]::before{',
            '    background-image:url("' + WHALE_SVG_DARK + '") !important;',
            '    filter:drop-shadow(0 0 6px rgba(120,150,255,.75));',
            '  }',
            '}',
            'html[data-theme="dark"] [data-slot="sidebar.brand.mark"]::before,',
            'html[data-theme="dark"] [data-slot="conversation.hero.brand.mark"]::before,',
            'body.dark [data-slot="sidebar.brand.mark"]::before,',
            'body.dark [data-slot="conversation.hero.brand.mark"]::before,',
            '.dark [data-slot="sidebar.brand.mark"]::before,',
             '.dark [data-slot="conversation.hero.brand.mark"]::before{',
            '  background-image:url("' + WHALE_SVG_DARK + '") !important;',
            '  filter:drop-shadow(0 0 6px rgba(120,150,255,.75));',
            '}',
            /* 2026-11-30 v13 需求⑤: 被强制放行的「下一步」按钮 */
            '.dsh-dbrand-btn-fix{',
            '  pointer-events:auto !important;opacity:1 !important;cursor:pointer !important;',
            '}',
            /* 2026-11-30 v13 需求⑥: 模型接入首屏提示条 */
            '.dsh-dbrand-model-hint{',
            '  position:relative;display:flex;align-items:flex-start;gap:8px;',
            '  margin:0 0 12px 0;padding:10px 12px;border-radius:10px;',
            '  font-size:13px;line-height:1.55;font-weight:600;color:#241d38;',
            '  background:linear-gradient(135deg,#ece2ff 0%,#d9c8ff 100%);',
            '  border:1px solid #b79bf5;box-shadow:0 4px 14px rgba(120,80,220,.28);',
            '}',
            '.dsh-dbrand-model-hint b{color:#5b21b6;}',
            '.dsh-dbrand-model-hint .dsh-dbrand-hint-x{',
            '  margin-left:auto;flex:none;cursor:pointer;border:0;background:transparent;',
            '  font-size:12px;font-weight:700;color:#5b21b6;padding:0 2px;',
            '}',
            '.dsh-dbrand-toast{',
            '  position:fixed;left:50%;bottom:32px;transform:translateX(-50%);',
            '  z-index:2147483000;max-width:420px;padding:10px 14px;border-radius:10px;',
            '  font-size:13px;line-height:1.5;color:#241d38;',
            '  background:linear-gradient(135deg,#ece2ff 0%,#d9c8ff 100%);',
            '  border:1px solid #b79bf5;box-shadow:0 8px 22px rgba(120,80,220,.4);',
            '}',
].join("\n");

        function ensureStyle() {
            if (document.getElementById("dsh-d-brand-style")) return;
            var el = document.createElement("style");
            el.id = "dsh-d-brand-style";
            el.textContent = CSS;
            (document.head || document.documentElement).appendChild(el);
        }

        // ---- 2) 底部「更多」按钮气泡引导 ----
        function tipSeen() {
            try { return sessionStorage.getItem(TIP_FLAG) === "1"; } catch (e) { return false; }
        }
        function markTipSeen() {
            try { sessionStorage.setItem(TIP_FLAG, "1"); } catch (e) {}
        }

        function findMoreButton() {
            var buttons = document.querySelectorAll('button[aria-label="账号菜单"]');
            for (var i = 0; i < buttons.length; i++) {
                var rect = buttons[i].getBoundingClientRect();
                if (rect.width > 0 && rect.height > 0) return buttons[i];
            }
            return null;
        }

        var tipEl = null;
        function showTip(button) {
            if (!document.body) return;
            if (!tipEl) {
                tipEl = document.createElement("div");
                tipEl.className = "dsh-dbrand-tip";
                tipEl.textContent = TIP_TEXT;
                document.body.appendChild(tipEl);
            }
            var rect = button.getBoundingClientRect();
            tipEl.style.left = Math.max(8, rect.left) + "px";
            tipEl.style.top = Math.max(8, rect.top - 38) + "px";
            tipEl.style.display = "block";
        }
        function hideTip() {
            if (tipEl) tipEl.style.display = "none";
        }

        var boundButton = null;
        function bindMoreButton() {
            ensureStyle();
            var button = findMoreButton();
            if (!button) { hideTip(); return; }
            if (button !== boundButton) {
                boundButton = button;
                button.classList.add("dsh-dbrand-pulse");
                button.addEventListener("click", function () {
                    markTipSeen();
                    hideTip();
                    // 菜单渲染后给「设置」项加一次闪烁
                    setTimeout(flashSettingsItem, 120);
                    setTimeout(flashSettingsItem, 400);
                }, true);
            }
            if (tipSeen()) { hideTip(); } else { showTip(button); }
        }

        function flashSettingsItem() {
            var menus = document.querySelectorAll('div[role="menu"]');
            for (var i = 0; i < menus.length; i++) {
                var items = menus[i].querySelectorAll('[role="menuitem"],button');
                for (var j = 0; j < items.length; j++) {
                    var text = (items[j].textContent || "").trim();
                    if (text.indexOf("设置") === 0 || text === "Settings") {
                        if (!items[j].classList.contains("dsh-dbrand-flash")) {
                            items[j].classList.add("dsh-dbrand-flash");
                        }
                        return;
                    }
                }
            }
        }

        // ================= 2026-11-30 v13 需求⑤⑥ =================
        // 识图模型引导(第2步)与模型接入界面均由上游插件 dsh-vision-router 提供,
        // 其源码不随本仓库分发, 因此在这里做客户端层兜底修复与提示增强。

        var GUIDE_FLAG = "dsh_dbrand_guide_skipped_v1";
        var HINT_FLAG = "dsh_dbrand_model_hint_v1";

        function normText(el) {
            return ((el && el.textContent) || "").replace(/\s+/g, "").trim();
        }
        function flagGet(key) {
            try { return localStorage.getItem(key) === "1"; } catch (e) { return false; }
        }
        function flagSet(key) {
            try { localStorage.setItem(key, "1"); } catch (e) {}
        }

        // 找出「引导弹窗」: 同时包含「结束引导」与「下一步」的可见容器
        function findGuideDialog() {
            var nodes = document.querySelectorAll(
                '[role="dialog"],[role="alertdialog"],[class*="dialog"],[class*="modal"],' +
                '[class*="guide"],[class*="onboarding"],[class*="tour"],[data-slot*="dialog"]'
            );
            for (var i = 0; i < nodes.length; i++) {
                var el = nodes[i];
                if (!el || !el.getBoundingClientRect) continue;
                var rect = el.getBoundingClientRect();
                if (rect.width < 120 || rect.height < 60) continue;
                var t = normText(el);
                if (t.indexOf("结束引导") === -1) continue;
                if (t.indexOf("下一步") === -1 && t.indexOf("继续") === -1) continue;
                return el;
            }
            return null;
        }

        function findNextButton(root) {
            var btns = root.querySelectorAll('button,[role="button"],a');
            for (var i = 0; i < btns.length; i++) {
                var t = normText(btns[i]);
                if (t === "下一步" || t === "继续" || t === "Next") return btns[i];
            }
            return null;
        }

        // 2026-12-01 v17 需求③: 「第2步 · 选择识图模型」引导里的「下一步」在上游插件
        // dsh-vision-router 内部始终是禁用态, 客户端层解除 disabled / pointer-events 也点不动,
        // 无法在源头修复。这里改为彻底去掉这段引导: 弹窗一出现就自动静默跳过,
        // 用户看不到该弹窗, 也不会再卡在点不动的「下一步」上。
        var autoSkipped = [];
        function findTextButton(root, texts) {
            var btns = root.querySelectorAll('button,[role="button"],a');
            for (var i = 0; i < btns.length; i++) {
                var t = normText(btns[i]);
                for (var j = 0; j < texts.length; j++) {
                    if (t === texts[j]) return btns[i];
                }
            }
            return null;
        }

        function autoSkipGuide() {
            var dialog = findGuideDialog();
            if (!dialog) return;
            if (autoSkipped.indexOf(dialog) !== -1) return;
            autoSkipped.push(dialog);
            // 1) 优先按插件自己的出口「结束引导」正常关闭, 避免只藏 DOM 导致内部状态不同步
            try {
                var closer = findTextButton(dialog, ["结束引导", "跳过", "关闭", "我知道了"]);
                if (closer) closer.click();
            } catch (e) {}
            // 2) 400ms 后弹窗还在就强行隐藏(连同遮罩), 全程不打扰用户、不弹任何提示
            setTimeout(function () {
                try {
                    if (!document.body || !document.body.contains(dialog)) return;
                    hideGuide(dialog);
                } catch (e) {}
            }, 400);
        }

        function showToast(msg) {
            try {
                var old = document.getElementById("dsh-dbrand-toast");
                if (old && old.parentNode) old.parentNode.removeChild(old);
                var el = document.createElement("div");
                el.id = "dsh-dbrand-toast";
                el.className = "dsh-dbrand-toast";
                el.textContent = msg;
                document.body.appendChild(el);
                setTimeout(function () {
                    if (el.parentNode) el.parentNode.removeChild(el);
                }, 9000);
            } catch (e) {}
        }

        function hideGuide(dialog) {
            try {
                var mask = dialog.parentElement;
                var guard = 0;
                while (mask && guard < 4) {
                    var cn = (mask.className || "").toString().toLowerCase();
                    if (cn.indexOf("overlay") >= 0 || cn.indexOf("backdrop") >= 0 ||
                        cn.indexOf("mask") >= 0 || cn.indexOf("modal") >= 0) break;
                    mask = mask.parentElement;
                    guard++;
                }
                if (mask && mask !== dialog) mask.style.display = "none";
                dialog.style.display = "none";
                try { dialog.remove && dialog.remove(); } catch (e) {}
            } catch (e) {}
        }

        // 需求⑥: 首次进入模型接入界面, 顶部加醒目提示
        function findModelDialog() {
            var nodes = document.querySelectorAll(
                '[role="dialog"],[class*="dialog"],[class*="modal"],[class*="setting"],' +
                '[class*="settings"],[data-slot*="settings"],[data-slot*="model"]'
            );
            for (var i = 0; i < nodes.length; i++) {
                var el = nodes[i];
                if (!el || !el.getBoundingClientRect) continue;
                var rect = el.getBoundingClientRect();
                if (rect.width < 240 || rect.height < 160) continue;
                var t = normText(el);
                if (t.indexOf("模型") === -1) continue;
                var strong = t.indexOf("接入") >= 0 || t.indexOf("密钥") >= 0 ||
                             t.indexOf("API") >= 0 || t.indexOf("Key") >= 0 ||
                             t.indexOf("提供方") >= 0 || t.indexOf("识图") >= 0;
                if (!strong) continue;
                return el;
            }
            return null;
        }

        function injectModelHint() {
            if (flagGet(HINT_FLAG)) return;
            var dialog = findModelDialog();
            if (!dialog) return;
            if (dialog.querySelector(".dsh-dbrand-model-hint")) return;
            var box = document.createElement("div");
            box.className = "dsh-dbrand-model-hint";
            var span = document.createElement("span");
            span.innerHTML = "就在这一页完成接入：选好<b>提供方/模型</b>，把 <b>API Key</b> 填进下面的输入框，点<b>「保存」或「接入」</b>即生效 —— "
                + "不用再去「模型」菜单里翻，识图模型也是在这一页配。";
            var x = document.createElement("button");
            x.className = "dsh-dbrand-hint-x";
            x.type = "button";
            x.textContent = "知道了";
            x.addEventListener("click", function () {
                flagSet(HINT_FLAG);
                if (box.parentNode) box.parentNode.removeChild(box);
            });
            box.appendChild(span);
            box.appendChild(x);
            try {
                var host = dialog.querySelector('[class*="content"],[class*="body"],form') || dialog;
                host.insertBefore(box, host.firstChild);
                // 出现即视为已提示, 避免每次开设置都刷屏
                flagSet(HINT_FLAG);
            } catch (e) {}
        }

        function runGuideAndHintFixes() {
            try { autoSkipGuide(); } catch (e) {}
            try { injectModelHint(); } catch (e) {}
        }
        // ================= /2026-11-30 v13 =================

        // ---- 3) 统一调度: DOM 变化后重试, 幂等 ----
        var scheduled = false;
        function schedule() {
            if (scheduled) return;
            scheduled = true;
            (window.requestAnimationFrame || window.setTimeout)(function () {
                scheduled = false;
                try { bindMoreButton(); } catch (e) {}
                try { runGuideAndHintFixes(); } catch (e) {}
            }, 16);
        }

        var observerStarted = false;
        function startObserver() {
            if (observerStarted) return;
            observerStarted = true;
            ensureStyle();
            schedule();
            if (window.MutationObserver && document.body) {
                var observer = new MutationObserver(function () { schedule(); });
                observer.observe(document.body, { childList: true, subtree: true });
            }
            window.addEventListener("resize", schedule);
            window.addEventListener("scroll", schedule, true);
            // 兜底轮询: 掉线重连/整页重渲染后仍能生效
            setInterval(schedule, 4000);
        }

        // ---- 插件契约 ----
        function apply(ctx) {
            startObserver();
            try { runGuideAndHintFixes(); } catch (e) {}
        }

        exports.apply = apply;
        return module.exports;
    },
});
