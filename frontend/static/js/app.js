(function() {
    "use strict";
    var A = {};
    window.app = A;
    window.A = A;
    
    var $ = function(id) { return document.getElementById(id); };
    
    A.msg = function(m) {
        var t = $("toast");
        if (!t) {
            t = document.createElement("div");
            t.id = "toast";
            t.style.cssText = "position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:rgba(0,0,0,0.85);color:#fff;padding:12px 24px;border-radius:8px;z-index:999;font-size:14px;";
            document.body.appendChild(t);
        }
        t.textContent = m;
        t.style.opacity = "1";
        setTimeout(function() { t.style.opacity = "0"; }, 3000);
    };
    
    A.exportReport = async function(url) {
        try {
            A.msg("正在生成报告...");
            var fullUrl = url.startsWith("http") ? url : window.location.origin + url;
            var resp = await fetch(fullUrl, {
                method: "GET",
                cache: "no-cache"
            });
            if (!resp.ok) {
                var errorData = await resp.json().catch(() => ({message: "请求失败"}));
                A.msg(errorData.message || "生成失败");
                return;
            }
            var data = await resp.json();
            if (data.status === "success" && data.url) {
                A.msg(data.message || "报告已生成，正在下载...");
                var downloadUrl = data.url.startsWith("http") ? data.url : window.location.origin + data.url;
                
                var link = document.createElement("a");
                link.href = downloadUrl;
                link.download = data.filename || "report";
                document.body.appendChild(link);
                link.click();
                setTimeout(function() {
                    link.remove();
                }, 500);
                
            } else {
                A.msg(data.message || "生成失败");
            }
        } catch (e) {
            console.error("Export report error:", e);
            A.msg("导出失败：" + e.message);
        }
    };
    
    A.batchExportNotices = async function(format) {
        var checkboxes = document.querySelectorAll(".violation-select:checked");
        var ids = [];
        checkboxes.forEach(function(cb) { ids.push(cb.value); });
        if (ids.length === 0) {
            A.msg("请先选择需要导出的违规记录");
            return;
        }
        try {
            A.msg("正在批量生成" + (format === "docx" ? "Word" : "PDF") + "通知单...");
            var resp = await fetch("/api/reports/rectification-notices/batch", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ids: ids, format: format })
            });
            var data = await resp.json();
            if (data.status === "success" && data.url) {
                A.msg(data.message + "（共" + (data.count || ids.length) + "条）");
                setTimeout(function() {
                    var link = document.createElement("a");
                    link.href = data.url;
                    link.download = data.filename;
                    document.body.appendChild(link);
                    link.click();
                    document.body.removeChild(link);
                }, 500);
            } else {
                A.msg(data.message || "批量生成失败");
            }
        } catch (e) {
            console.error("Batch export error:", e);
            A.msg("批量导出失败");
        }
    };
    
    A.loadReports = async function() {
        try {
            var resp = await fetch("/api/reports/files");
            var data = await resp.json();
            var list = $("reportFilesList");
            var outputDir = $("reportOutputDir");
            if (outputDir && data.output_dir) {
                outputDir.textContent = data.output_dir;
            }
            if (!list) { return; }
            var files = data.files || [];
            if (files.length === 0) {
                list.innerHTML = "<div class=\"empty-state\"><p>暂无导出文件</p></div>";
                return;
            }
            var html = "<table class=\"report-files-table\"><thead><tr><th>文件名</th><th>大小</th><th>时间</th><th>操作</th></tr></thead><tbody>";
            for (var i = 0; i < files.length; i++) {
                var f = files[i];
                var size = f.size < 1024 ? f.size + " B" : (f.size < 1024 * 1024 ? (f.size / 1024).toFixed(1) + " KB" : (f.size / (1024 * 1024)).toFixed(2) + " MB");
                html += "<tr><td>" + f.name + "</td><td>" + size + "</td><td>" + f.mtime + "</td><td><a href=\"" + f.url + "\" target=\"_blank\" class=\"download-link\">下载</a></td></tr>";
            }
            html += "</tbody></table>";
            list.innerHTML = html;
        } catch (e) { console.error("Load reports error:", e); }
    };
    
    A.toggleSelectViolations = function() {
        var checkboxes = document.querySelectorAll(".violation-select");
        var allChecked = true;
        checkboxes.forEach(function(cb) { if (!cb.checked) allChecked = false; });
        checkboxes.forEach(function(cb) { cb.checked = !allChecked; });
        A.msg((!allChecked ? "已全选" : "已取消全选") + " " + checkboxes.length + " 条记录");
    };

    A._historyRecords = [];
    A.loadHistory = async function() {
        try {
            var resp = await fetch("/api/history");
            var data = await resp.json();
            A._historyRecords = data;
            var list = $("historyList");
            if (!list) { return; }
            if (data.length === 0) {
                list.innerHTML = "<div class=\"empty-state\"><p>暂无检测记录</p></div>";
                return;
            }
            var groups = {};
            for (var i = 0; i < data.length; i++) {
                var h = data[i];
                var ts = h.timestamp || "";
                var dateKey = ts.length >= 10 ? ts.substring(0, 10) : "未知日期";
                if (!groups[dateKey]) { groups[dateKey] = []; }
                groups[dateKey].push({ data: h, index: i });
            }
            var dateKeys = Object.keys(groups).sort().reverse();
            var html = "";
            var today = new Date();
            var todayStr = today.getFullYear() + "-" + String(today.getMonth() + 1).padStart(2, '0') + "-" + String(today.getDate()).padStart(2, '0');
            for (var gi = 0; gi < dateKeys.length; gi++) {
                var dk = dateKeys[gi];
                var items = groups[dk];
                var totalAlerts = 0;
                for (var ji = 0; ji < items.length; ji++) {
                    totalAlerts += items[ji].data.total_alerts || 0;
                }
                var dateLabel = dk === todayStr ? "今天" : dk;
                html += "<div class=\"history-date-group\">";
                html += "<div class=\"history-date-header\" data-group=\"hist-" + gi + "\">";
                html += "<span class=\"date-arrow\">▼</span>";
                html += "<span>" + dateLabel + "</span>";
                html += "<div>";
                html += "<span class=\"history-date-count\">" + items.length + "条</span>";
                if (totalAlerts > 0) {
                    html += "<span class=\"history-date-alerts\">告警" + totalAlerts + "</span>";
                }
                html += "</div></div>";
                html += "<div class=\"history-rows\" data-group-body=\"hist-" + gi + "\">";
                for (var ri = 0; ri < items.length; ri++) {
                    var item = items[ri];
                    var rec = item.data;
                    var idx = item.index;
                    var isAlert = (rec.total_alerts || 0) > 0;
                    var imgUrl = rec.filename ? "/results/" + encodeURIComponent(rec.filename) : "";
                    var titleTxt = (rec.filename || "检测记录").replace(/^result_/, "").replace(/_\d+\.(jpg|png|bmp)$/i, "");
                    if (titleTxt.length > 30) { titleTxt = titleTxt.substring(0, 30) + "..."; }
                    var timeOnly = rec.timestamp ? rec.timestamp.substring(11, 19) : "";
                    html += "<div class=\"history-row\" data-history-index=\"" + idx + "\">";
                    if (imgUrl) {
                        html += "<img class=\"history-row-thumb\" src=\"" + imgUrl + "\" alt=\"缩略图\" />";
                    } else {
                        html += "<div class=\"history-row-thumb-placeholder\"><svg viewBox=\"0 0 24 24\" width=\"24\" height=\"24\"><rect x=\"3\" y=\"3\" width=\"18\" height=\"18\" rx=\"2\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.5\"/><circle cx=\"8.5\" cy=\"8.5\" r=\"1.5\" fill=\"currentColor\"/><polyline points=\"21 15 16 10 5 21\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.5\"/></svg></div>";
                    }
                    html += "<div class=\"history-row-info\">";
                    html += "<div class=\"history-row-title\">" + (isAlert ? "⚠ " : "✓ ") + (titleTxt || "检测记录") + "</div>";
                    html += "<div class=\"history-row-meta\">";
                    html += "<span class=\"history-row-time\">" + timeOnly + "</span>";
                    html += "<span class=\"history-row-badge " + (isAlert ? "alert" : "normal") + "\">" + (isAlert ? "告警" : "正常") + "</span>";
                    html += "</div></div>";
                    html += "<div class=\"history-row-stats\">";
                    html += "<div class=\"history-row-stat\"><span>检测</span><span class=\"history-row-stat-value\">" + (rec.total_detections || 0) + "</span></div>";
                    html += "<div class=\"history-row-stat " + (isAlert ? "alert" : "normal") + "\"><span>告警</span><span class=\"history-row-stat-value\">" + (rec.total_alerts || 0) + "</span></div>";
                    if (rec.violations_count > 0) {
                        html += "<div class=\"history-row-stat alert\"><span>违规</span><span class=\"history-row-stat-value\">" + rec.violations_count + "</span></div>";
                    }
                    if ((rec.pending_count || 0) > 0) {
                        html += "<div class=\"history-row-stat pending\"><span>待整改</span><span class=\"history-row-stat-value\">" + rec.pending_count + "</span></div>";
                    }
                    if ((rec.resolved_count || 0) > 0) {
                        html += "<div class=\"history-row-stat resolved\"><span>已整改</span><span class=\"history-row-stat-value\">" + rec.resolved_count + "</span></div>";
                    }
                    html += "</div></div>";
                }
                html += "</div></div>";
            }
            list.innerHTML = html;
            var dateHeaders = list.querySelectorAll(".history-date-header");
            for (var dh = 0; dh < dateHeaders.length; dh++) {
                dateHeaders[dh].addEventListener("click", function(e) {
                    if (e.target.closest(".history-row")) { return; }
                    var groupBody = list.querySelector("[data-group-body=\"" + this.getAttribute("data-group") + "\"]");
                    if (groupBody) {
                        groupBody.style.display = (groupBody.style.display === "none") ? "block" : "none";
                    }
                    this.classList.toggle("collapsed");
                });
            }
            list.onclick = function(e) {
                var row = e.target.closest(".history-row");
                if (row) {
                    var idx = parseInt(row.getAttribute("data-history-index"));
                    if (!isNaN(idx) && A._historyRecords[idx]) {
                        A.showHistoryDetail(A._historyRecords[idx]);
                    }
                }
            };
        } catch (e) { console.error("Load history error:", e); }
    };

    // 显示历史记录详情（模态框）
    A.showHistoryDetail = function(rec) {
        if (!rec) { return; }
        var timeOnly = rec.timestamp ? rec.timestamp.substring(11, 19) : "";
        var dateOnly = rec.timestamp ? rec.timestamp.substring(0, 10) : "";
        var isAlert = (rec.total_alerts || 0) > 0;
        var imgUrl = rec.filename ? "/results/" + encodeURIComponent(rec.filename) : "";
        var statusBadge = isAlert
            ? '<span class="sidebar-badge alert">告警 ' + rec.total_alerts + '</span>'
            : '<span class="sidebar-badge normal">正常</span>';

        var detCount = rec.total_detections || 0;
        var imgSize = rec.image_size || "";
        var violationsCount = rec.violations_count || 0;
        var pendingCount = rec.pending_count || 0;
        var resolvedCount = rec.resolved_count || 0;

        var html = '<div class="modal-overlay" onclick="app.closeHistoryModal()">';
        html += '<div class="modal-container" onclick="event.stopPropagation()" style="max-width:700px;">';
        html += '<div class="modal-header">';
        html += '<h3>检测记录详情</h3>';
        html += '<button class="modal-close" onclick="app.closeHistoryModal()"><svg viewBox="0 0 20 20" width="16" height="16"><path fill="currentColor" d="M10 8.586L15.353 3.232a1 1 0 1 1 1.414 1.414L11.414 10l5.353 5.353a1 1 0 0 1-1.414 1.414L10 11.414 4.647 16.768a1 1 0 0 1-1.414-1.414L8.586 10 3.232 4.647a1 1 0 0 1 1.414-1.414L10 8.586z"/></svg></button>';
        html += '</div>';
        html += '<div class="modal-body">';

        html += '<div class="detail-meta-row" style="margin-bottom:16px;">';
        html += '<span>📅 ' + dateOnly + ' ' + timeOnly + '</span>';
        html += statusBadge;
        html += '</div>';

        if (imgUrl) {
            html += '<div class="detail-image-section" style="margin-bottom:16px;"><img src="' + imgUrl + '" alt="检测图片" style="max-width:100%;border-radius:8px;"/></div>';
        }

        html += '<div class="detail-section-title" style="font-size:14px;font-weight:600;color:#fff;margin-bottom:12px;">检测概览</div>';
        html += '<div class="detail-info-grid" style="display:grid;grid-template-columns:repeat(2,1fr);gap:12px;margin-bottom:16px;">';
        html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">检测目标</div><div class="info-value" style="font-size:18px;font-weight:600;color:#fff;">' + detCount + ' 个</div></div>';
        html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">告警数量</div><div class="info-value" style="font-size:18px;font-weight:600;color:' + (isAlert ? '#ef4444' : '#22c55e') + ';">' + (rec.total_alerts || 0) + '</div></div>';
        if (violationsCount > 0) {
            html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">违规项</div><div class="info-value" style="font-size:18px;font-weight:600;color:#fff;">' + violationsCount + ' 项</div></div>';
            if (pendingCount > 0) html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">待整改</div><div class="info-value" style="font-size:18px;font-weight:600;color:#ef4444;">' + pendingCount + '</div></div>';
            if (resolvedCount > 0) html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">已整改</div><div class="info-value" style="font-size:18px;font-weight:600;color:#22c55e;">' + resolvedCount + '</div></div>';
        }
        if (imgSize) html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">图片尺寸</div><div class="info-value" style="font-size:18px;font-weight:600;color:#fff;">' + imgSize + '</div></div>';
        html += '</div>';

        if (rec.filename) {
            html += '<div class="detail-section-title" style="font-size:14px;font-weight:600;color:#fff;margin-bottom:12px;">文件信息</div>';
            html += '<div class="detail-info-card" style="background:rgba(0,0,0,0.3);padding:12px;border-radius:8px;"><div class="info-label" style="font-size:12px;color:#888;margin-bottom:4px;">文件名</div><div class="info-value" style="font-size:13px;font-weight:400;color:#fff;word-break:break-all;">' + rec.filename + '</div></div>';
        }

        html += '</div></div></div>';

        document.body.insertAdjacentHTML("beforeend", html);
    };

    A.closeHistoryModal = function() {
        var modal = document.querySelector(".modal-overlay");
        if (modal) { modal.remove(); }
    };
    
    A.initLogout = function() {
        var logoutBtn = $("logoutBtn");
        if (logoutBtn) {
            logoutBtn.onclick = function(e) {
                e.stopPropagation();
                var dropdown = $("userMenuDropdown");
                var menuBtn = $("userMenuBtn");
                if (dropdown) dropdown.classList.remove("show");
                if (menuBtn) menuBtn.classList.remove("active");
                A.handleLogout();
            };
        }
    };
    A.initSamples = function() {
        var btn = $("samplesUploadBtn");
        var inp = $("samplesFileInput");
        if (btn && inp) {
            btn.onclick = function() { inp.click(); };
            inp.onchange = function(e) {
                if (e.target.files && e.target.files[0]) {
                    A.uploadSample(e.target.files[0]);
                }
            };
        }
        var refreshBtn = $("refreshSamples");
        if (refreshBtn) {
            refreshBtn.onclick = function() { A.loadSamples(); };
        }
        var filter = $("sampleTypeFilter");
        if (filter) {
            filter.onchange = function() { A.loadSamples(); };
        }
    };
    
    A.uploadSample = async function(file) {
        var radios = document.querySelectorAll('input[name="sampleType"]');
        var sampleType = 'helmet';
        for (var i = 0; i < radios.length; i++) {
            if (radios[i].checked) {
                sampleType = radios[i].value;
                break;
            }
        }
        var fd = new FormData();
        fd.append("image", file);
        fd.append("type", sampleType);
        try {
            A.msg("正在上传样本...");
            var resp = await fetch("/api/ppe-samples", { method: "POST", body: fd });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg(data.message);
                A.loadSamples();
            } else {
                A.msg(data.message || "上传失败");
            }
        } catch (e) {
            A.msg("上传失败：" + e.message);
        }
    };
    
    A.loadSamples = async function() {
        try {
            var filter = $("sampleTypeFilter");
            var type = filter ? filter.value : 'all';
            var url = type === 'all' ? '/api/ppe-samples' : '/api/ppe-samples?type=' + type;
            var resp = await fetch(url);
            var data = await resp.json();
            var grid = $("samplesGrid");
            var helmetCount = $("statHelmetSamples");
            var vestCount = $("statVestSamples");
            if (helmetCount || vestCount) {
                var countResp = await fetch("/api/ppe-samples/count");
                var countData = await countResp.json();
                if (countData.status === "success") {
                    if (helmetCount) { helmetCount.textContent = countData.counts.helmet || 0; }
                    if (vestCount) { vestCount.textContent = countData.counts.vest || 0; }
                }
            }
            if (!grid) { return; }
            var samples = data.samples || [];
            if (samples.length === 0) {
                grid.innerHTML = "<div class=\"empty-state\"><p>暂无样本</p><p class=\"hint\">上传样本图片来训练识别模型</p></div>";
                return;
            }
            var html = "";
            for (var i = 0; i < samples.length; i++) {
                var s = samples[i];
                var typeLabel = s.type === 'helmet' ? '安全帽' : '反光衣';
                var fname = s.image_path ? s.image_path.replace(/\\/g, '/').split('/').pop() : '';
                html += "<div class=\"sample-card\">";
                if (fname) {
                    html += "<img src=\"/samples/" + encodeURIComponent(fname) + "\" class=\"sample-image\" alt=\"" + typeLabel + "\"/>";
                }
                html += "<div class=\"sample-info\">";
                html += "<span class=\"sample-type\">" + typeLabel + "</span>";
                html += "<span class=\"sample-time\">" + (s.created_at || "") + "</span>";
                html += "</div>";
                html += "<button class=\"sample-delete\" onclick=\"app.deleteSample(" + s.id + ")\">删除</button>";
                html += "</div>";
            }
            grid.innerHTML = html;
        } catch (e) { console.error("Load samples error:", e); }
    };
    
    A.deleteSample = async function(id) {
        if (!confirm("确定删除该样本？")) { return; }
        try {
            var resp = await fetch("/api/ppe-samples/" + id, { method: "DELETE" });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg(data.message);
                A.loadSamples();
            } else {
                A.msg(data.message || "删除失败");
            }
        } catch (e) {
            A.msg("删除失败");
        }
    };
    
    A.initUserCenter = function() {
        var menuBtn = $("userMenuBtn");
        var dropdown = $("userMenuDropdown");
        var btn = $("userCenterBtn");
        var modal = $("userModal");
        var closeBtn = $("userModalClose");
        
        if (menuBtn && dropdown) {
            menuBtn.onclick = function(e) {
                e.stopPropagation();
                dropdown.classList.toggle("show");
                menuBtn.classList.toggle("active");
            };
        }
        
        document.addEventListener("click", function(e) {
            if (!e.target.closest(".user-menu")) {
                dropdown.classList.remove("show");
                menuBtn.classList.remove("active");
            }
        });
        
        if (btn && modal) {
            btn.onclick = function(e) {
                e.stopPropagation();
                dropdown.classList.remove("show");
                menuBtn.classList.remove("active");
                A.loadUserStats();
                A.loadSystemStatus();
                modal.style.display = "flex";
            };
        }
        
        if (closeBtn && modal) {
            closeBtn.onclick = function() {
                modal.style.display = "none";
            };
        }
        
        if (modal) {
            modal.onclick = function(e) {
                if (e.target === modal) {
                    modal.style.display = "none";
                }
            };
        }
        
        var saveBtn = $("saveUserSettings");
        if (saveBtn) {
            saveBtn.onclick = function() {
                A.saveUserSettings();
            };
        }
    };
    
    A.loadUserStats = async function() {
        try {
            var resp = await fetch("/api/user/stats");
            var data = await resp.json();
            if (data.status === "success") {
                var total = $("userTotalDetections");
                var alerts = $("userAlerts");
                var reports = $("userReports");
                if (total) total.textContent = data.stats.total_detections || 0;
                if (alerts) alerts.textContent = data.stats.total_alerts || 0;
                if (reports) reports.textContent = data.stats.total_reports || 0;
            }
        } catch (e) {
            console.error("Load user stats error:", e);
        }
    };
    
    A.saveUserSettings = function() {
        var mode = $("userDetectionMode").value;
        var autoNotice = $("userAutoNotice").checked;
        
        localStorage.setItem("detection_mode", mode);
        localStorage.setItem("auto_notice", autoNotice ? "1" : "0");
        
        A.msg("设置已保存");
        $("userModal").style.display = "none";
    };
    
    // ==================== 登录认证相关 ====================
    A.checkLoginStatus = async function() {
        try {
            var resp = await fetch("/api/auth/check");
            var data = await resp.json();
            if (data.authenticated) {
                // 已登录，隐藏登录遮罩
                var loginOverlay = $("loginOverlay");
                if (loginOverlay) loginOverlay.classList.add("hidden");
                // 更新用户名显示
                var userName = $("userName");
                if (userName && data.username) userName.textContent = data.username;
            } else {
                // 未登录，显示登录遮罩
                A.showLogin();
            }
        } catch (e) {
            // 接口请求失败也显示登录页
            A.showLogin();
        }
    };
    
    A.showLogin = function() {
        var loginOverlay = $("loginOverlay");
        if (loginOverlay) loginOverlay.classList.remove("hidden");
        // 聚焦密码输入框
        setTimeout(function() {
            var pwdInput = $("loginPassword");
            if (pwdInput) pwdInput.focus();
        }, 100);
    };
    
    A.hideLogin = function() {
        var loginOverlay = $("loginOverlay");
        if (loginOverlay) loginOverlay.classList.add("hidden");
    };
    
    A.initLoginForm = function() {
        var loginBtn = $("loginBtn");
        var passwordInput = $("loginPassword");
        var usernameInput = $("loginUsername");
        var errorDiv = $("loginError");
        
        if (loginBtn) {
            loginBtn.onclick = function() { A.doLogin(); };
        }
        
        if (passwordInput) {
            passwordInput.onkeypress = function(e) {
                if (e.key === "Enter") { A.doLogin(); }
            };
        }
        
        // 全局监听fetch，遇到401未登录自动跳转到登录页
        var originalFetch = window.fetch;
        window.fetch = async function() {
            var resp = await originalFetch.apply(this, arguments);
            if (resp.status === 401) {
                A.showLogin();
                // 清空错误信息
                if (errorDiv) {
                    errorDiv.textContent = "登录已过期，请重新登录";
                    errorDiv.style.display = "block";
                }
            }
            return resp;
        };
    };
    
    A.doLogin = async function() {
        var usernameInput = $("loginUsername");
        var passwordInput = $("loginPassword");
        var errorDiv = $("loginError");
        var loginBtn = $("loginBtn");
        
        var username = usernameInput ? usernameInput.value.trim() : "";
        var password = passwordInput ? passwordInput.value : "";
        
        if (!username || !password) {
            if (errorDiv) {
                errorDiv.textContent = "请输入用户名和密码";
                errorDiv.style.display = "block";
            }
            return;
        }
        
        if (loginBtn) loginBtn.disabled = true;
        if (loginBtn) loginBtn.textContent = "登录中...";
        
        try {
            var resp = await fetch("/api/auth/login", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({username: username, password: password})
            });
            var data = await resp.json();
            
            if (resp.ok && data.status === "success") {
                // 登录成功
                if (errorDiv) errorDiv.style.display = "none";
                if (passwordInput) passwordInput.value = "";
                A.hideLogin();
                A.msg("登录成功，欢迎回来");
                // 刷新数据
                A.loadCams();
                A.loadDash();
                A.loadVio();
                A.loadReports();
                A.loadSamples();
            } else {
                if (errorDiv) {
                    errorDiv.textContent = data.message || "用户名或密码错误";
                    errorDiv.style.display = "block";
                }
            }
        } catch (e) {
            if (errorDiv) {
                errorDiv.textContent = "网络错误，请重试";
                errorDiv.style.display = "block";
            }
        } finally {
            if (loginBtn) loginBtn.disabled = false;
            if (loginBtn) loginBtn.textContent = "登 录";
        }
    };
    
    A.doLogout = async function() {
        try {
            await fetch("/api/auth/logout", {method: "POST"});
        } catch (e) {
            console.error("Logout error:", e);
        }
        // 清除本地存储并跳转到登录页
        localStorage.clear();
        // 禁用浏览器后退
        window.location.replace("/login");
    };
    
    A.initAdminCenter = function() {
        var modal = $("userModal");
        
        var clearViolationsBtn = $("adminClearViolations");
        if (clearViolationsBtn) {
            clearViolationsBtn.onclick = function() {
                A.adminClearViolations();
            };
        }
        
        var clearHistoryBtn = $("adminClearHistory");
        if (clearHistoryBtn) {
            clearHistoryBtn.onclick = function() {
                A.adminClearHistory();
            };
        }
        
        var backupBtn = $("adminBackupDB");
        if (backupBtn) {
            backupBtn.onclick = function() {
                A.adminBackupDB();
            };
        }
        
        var exportBtn = $("adminExportAll");
        if (exportBtn) {
            exportBtn.onclick = function() {
                A.adminExportAll();
            };
        }
        
        var changePwdBtn = $("changeAdminPassword");
        if (changePwdBtn) {
            changePwdBtn.onclick = function() {
                A.changeAdminPassword();
            };
        }
        
        var logoutBtn = $("logoutBtn");
        if (logoutBtn) {
            logoutBtn.onclick = function() {
                if (confirm("确定要退出登录吗？")) {
                    // 关闭弹窗
                    modal.style.display = "none";
                    // 调用退出登录接口
                    A.msg("已退出登录");
                    A.doLogout();
                }
            };
        }
        
        var passwordModal = $("passwordModal");
        var passwordModalClose = $("passwordModalClose");
        var confirmPasswordBtn = $("confirmPasswordBtn");
        var adminPasswordInput = $("adminPasswordInput");
        
        if (passwordModalClose && passwordModal) {
            passwordModalClose.onclick = function() {
                A.closePasswordModal();
            };
        }
        
        if (passwordModal) {
            passwordModal.onclick = function(e) {
                if (e.target === passwordModal) {
                    A.closePasswordModal();
                }
            };
        }
        
        if (confirmPasswordBtn) {
            confirmPasswordBtn.onclick = function() {
                A.confirmAdminPassword();
            };
        }
        
        if (adminPasswordInput) {
            adminPasswordInput.onkeypress = function(e) {
                if (e.key === "Enter") {
                    A.confirmAdminPassword();
                }
            };
        }
    };
    
    A.loadSystemStatus = async function() {
        try {
            var resp = await fetch("/api/system/status");
            var data = await resp.json();
            if (data.status === "success") {
                var yoloStatus = $("sysYoloStatus");
                var dbStatus = $("sysDbStatus");
                if (yoloStatus) {
                    yoloStatus.textContent = data.yolo_loaded ? "已加载" : "未加载";
                    yoloStatus.className = "status-value" + (data.yolo_loaded ? " online" : " error");
                }
                if (dbStatus) {
                    dbStatus.textContent = data.db_connected ? "已连接" : "未连接";
                    dbStatus.className = "status-value" + (data.db_connected ? " online" : " error");
                }
            }
        } catch (e) {
            console.error("Load system status error:", e);
        }
    };
    
    A._pendingAdminAction = null;
    
    A.showPasswordModal = function(action) {
        A._pendingAdminAction = action;
        var modal = $("passwordModal");
        var input = $("adminPasswordInput");
        if (modal) {
            modal.style.display = "flex";
        }
        if (input) {
            input.value = "";
            input.focus();
        }
    };
    
    
    A.handleLogout = async function() {
        try {
            var resp = await fetch("/api/auth/logout", {
                method: "POST",
                headers: { "Content-Type": "application/json" }
            });
            var data = await resp.json();
            A.msg(data.message || "已退出登录");
            setTimeout(function() {
                window.location.href = "/login";
            }, 500);
        } catch (e) {
            console.error("Logout error:", e);
            window.location.href = "/login";
        }
    };
    A.closePasswordModal = function() {
        var modal = $("passwordModal");
        if (modal) {
            modal.style.display = "none";
        }
        A._pendingAdminAction = null;
    };
    
    A.confirmAdminPassword = async function() {
        var input = $("adminPasswordInput");
        var password = input ? input.value.trim() : "";
        
        if (!password) {
            A.msg("请输入管理员密码");
            return;
        }
        
        try {
            var resp = await fetch("/api/admin/verify-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            var data = await resp.json();
            
            if (data.status === "success") {
                A.closePasswordModal();
                if (A._pendingAdminAction) {
                    A._pendingAdminAction(password);
                }
            } else {
                A.msg(data.message || "密码验证失败");
            }
        } catch (e) {
            A.msg("密码验证失败");
        }
    };
    
    A.adminClearViolations = function() {
        A.showPasswordModal(function(password) {
            A._doClearViolations(password);
        });
    };
    
    A._doClearViolations = async function(password) {
        try {
            var resp = await fetch("/api/admin/clear-violations", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg(data.message);
                A.loadVio();
            } else {
                A.msg(data.message || "操作失败");
            }
        } catch (e) {
            A.msg("操作失败");
        }
    };
    
    A.adminClearHistory = function() {
        A.showPasswordModal(function(password) {
            A._doClearHistory(password);
        });
    };
    
    A._doClearHistory = async function(password) {
        try {
            var resp = await fetch("/api/admin/clear-history", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg(data.message);
                A.loadHistory();
            } else {
                A.msg(data.message || "操作失败");
            }
        } catch (e) {
            A.msg("操作失败");
        }
    };
    
    A.adminBackupDB = function() {
        A.showPasswordModal(function(password) {
            A._doBackupDB(password);
        });
    };
    
    A._doBackupDB = async function(password) {
        try {
            A.msg("正在备份数据库...");
            var resp = await fetch("/api/admin/backup-db", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg("备份成功：" + data.filename);
            } else {
                A.msg(data.message || "备份失败");
            }
        } catch (e) {
            A.msg("备份失败");
        }
    };
    
    A.adminExportAll = function() {
        A.showPasswordModal(function(password) {
            A._doExportAll(password);
        });
    };
    
    A._doExportAll = async function(password) {
        try {
            A.msg("正在导出数据...");
            var resp = await fetch("/api/admin/export-all", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: password })
            });
            var blob = await resp.blob();
            var url = window.URL.createObjectURL(blob);
            var a = document.createElement("a");
            a.href = url;
            a.download = "ai_safety_data_export.json";
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            window.URL.revokeObjectURL(url);
            A.msg("导出成功");
        } catch (e) {
            A.msg("导出失败");
        }
    };
    
    A.changeAdminPassword = async function() {
        var oldPwd = $("adminOldPassword").value;
        var newPwd = $("adminNewPassword").value;
        var confirmPwd = $("adminConfirmPassword").value;
        
        if (!oldPwd || !newPwd || !confirmPwd) {
            A.msg("请填写所有密码字段");
            return;
        }
        
        if (newPwd !== confirmPwd) {
            A.msg("新密码与确认密码不一致");
            return;
        }
        
        try {
            var resp = await fetch("/api/admin/change-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ old_password: oldPwd, new_password: newPwd })
            });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg(data.message);
                $("adminOldPassword").value = "";
                $("adminNewPassword").value = "";
                $("adminConfirmPassword").value = "";
            } else {
                A.msg(data.message || "修改失败");
            }
        } catch (e) {
            A.msg("修改失败");
        }
    };
    
    A.initParticles = function() {
        var particleCanvas = $("particleCanvas");
        if (!particleCanvas) return;
        
        var ctx = particleCanvas.getContext("2d");
        var particles = [];
        
        particleCanvas.width = window.innerWidth;
        particleCanvas.height = window.innerHeight;
        
        window.addEventListener("resize", function() {
            particleCanvas.width = window.innerWidth;
            particleCanvas.height = window.innerHeight;
        });
        
        for (var i = 0; i < 80; i++) {
            particles.push({
                x: Math.random() * particleCanvas.width,
                y: Math.random() * particleCanvas.height,
                vx: (Math.random() - 0.5) * 0.3,
                vy: (Math.random() - 0.5) * 0.3,
                size: Math.random() * 2 + 1,
                alpha: Math.random() * 0.5 + 0.2
            });
        }
        
        var animate = function() {
            ctx.clearRect(0, 0, particleCanvas.width, particleCanvas.height);
            for (var i = 0; i < particles.length; i++) {
                var p = particles[i];
                p.x += p.vx;
                p.y += p.vy;
                if (p.x < -10) p.x = particleCanvas.width + 10;
                if (p.x > particleCanvas.width + 10) p.x = -10;
                if (p.y < -10) p.y = particleCanvas.height + 10;
                if (p.y > particleCanvas.height + 10) p.y = -10;
                ctx.beginPath();
                ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
                ctx.fillStyle = "rgba(0, 240, 255, " + p.alpha + ")";
                ctx.fill();
            }
            requestAnimationFrame(animate);
        };
        animate();
    };
    
    A.initUpload = function() {
        var btn = $("uploadBtn");
        var inp = $("fileInput");
        var area = $("uploadArea");
        if (btn && inp) {
            btn.onclick = function() { inp.click(); };
            inp.onchange = function(e) {
                if (e.target.files && e.target.files[0]) {
                    A.analyze(e.target.files[0]);
                }
            };
        }
        if (area) {
            area.ondragover = function(e) { e.preventDefault(); area.classList.add("dragover"); };
            area.ondragleave = function() { area.classList.remove("dragover"); };
            area.ondrop = function(e) {
                e.preventDefault();
                area.classList.remove("dragover");
                if (e.dataTransfer.files && e.dataTransfer.files[0]) {
                    A.analyze(e.dataTransfer.files[0]);
                }
            };
        }
        var reb = $("reuploadBtn");
        if (reb) {
            reb.onclick = function() { if (inp) inp.click(); };
        }
        var alertClose = $("alertClose");
        var alertToast = $("alertToast");
        if (alertClose && alertToast) {
            alertClose.onclick = function() {
                alertToast.classList.remove("show");
            };
        }
    };
    
    A.analyze = async function(file) {
        var prev = $("uploadPreview");
        var empty = $("resultEmpty");
        var cont = $("resultContent");
        var img = $("previewImage");
        if (img) {
            img.src = URL.createObjectURL(file);
            img.style.display = "block";
        }
        if (prev) { prev.style.display = "block"; }
        if (empty) {
            empty.style.display = "block";
            empty.innerHTML = "<div class=\"loading\">Analyzing...</div>";
        }
        if (cont) { cont.style.display = "none"; }
        
        var fd = new FormData();
        fd.append("image", file);
        try {
            var resp = await fetch("/api/analyze", { method: "POST", body: fd });
            var data = await resp.json();
            if (data.status === "success") {
                A.showRes(data);
            } else {
                A.msg(data.message || "Failed");
            }
        } catch (e) {
            A.msg("Request failed");
        }
    };
    
    A.showRes = function(r) {
        A.lastDetection = r; // 保存最近一次检测结果，供AI哨兵引用上下文
        var empty = $("resultEmpty");
        var cont = $("resultContent");
        var img = $("resultImage");
        var sum = $("resultSummary");
        if (empty) { empty.style.display = "none"; }
        if (cont) { cont.style.display = "block"; }
        if (img) {
            if (r.result_image) {
                img.src = "data:image/jpeg;base64," + r.result_image;
                img.style.display = "block";
            } else {
                var preview = $("previewImage");
                if (preview && preview.src) {
                    img.src = preview.src;
                    img.style.display = "block";
                } else {
                    img.removeAttribute("src");
                    img.style.display = "none";
                }
            }
        }
        if (sum) {
            if ((r.total_detections || 0) === 0) {
                sum.innerHTML = '<div class="summary-item safe"><span class="summary-label">检测结果</span><span class="summary-value">未发现目标</span></div>';
            } else {
                sum.innerHTML = "";
            }
        }
        
        var statTotal = $("statTotal");
        var statAlert = $("statAlert");
        var statTime = $("statTime");
        var statAccuracy = $("statAccuracy");
        if (statTotal) { statTotal.textContent = r.total_detections || 0; }
        if (statAlert) { statAlert.textContent = r.alert_count || 0; }
        if (statTime) { statTime.textContent = (r.elapsed || 0).toFixed(1); }
        
        var alertCount = r.alert_count || 0;
        var detCount = r.total_detections || 0;
        var score = detCount > 0 ? Math.max(0, 100 - (alertCount / detCount) * 50) : 92;
        if (statAccuracy) { statAccuracy.textContent = Math.round(score) + "%"; }
        
        var detItems = $("detectionItems");
        if (detItems) {
            var dets = r.detections || [];
            if (dets.length === 0) {
                detItems.innerHTML = "<div class=\"empty-state\"><p>暂无检测数据</p></div>";
            } else {
                var html = "";
                for (var i = 0; i < dets.length; i++) {
                    var d = dets[i];
                    var cls = d.alert ? "alert" : "safe";
                    var bbox = d.bbox ? " | 位置: " + d.bbox.join(", ") : "";
                    var conf = d.confidence ? " | 置信度: " + (d.confidence * 100).toFixed(1) + "%" : "";
                    html += "<div class=\"detection-item " + cls + "\">";
                    html += "<span class=\"det-type\">" + (d.label || d.type || "未知") + "</span>";
                    html += "<span class=\"det-info\">" + bbox + conf + "</span>";
                    html += "</div>";
                }
                detItems.innerHTML = html;
            }
        }
        
        A.loadHistory();
        A.loadDash();
        
        var alertCount = r.alert_count || 0;
        if (alertCount > 0) {
            var alertToast = $("alertToast");
            var alertMessage = $("alertMessage");
            if (alertToast && alertMessage) {
                alertMessage.textContent = "发现 " + alertCount + " 项安全隐患，请及时处理！";
                alertToast.classList.add("show");
                setTimeout(function() {
                    alertToast.classList.remove("show");
                }, 5000);
            }
        }
    };
    
    A.initVideo = function() {
        var btn = $("videoUploadBtn");
        var inp = $("videoFileInput");
        // 初始状态：结果区显示空状态
        var detList = $("videoDetectionList");
        var emptyState = $("videoEmptyState");
        var frameImg = $("videoFrameImage");
        if (frameImg) {
            frameImg.style.display = "none";
        }
        if (detList && emptyState) {
            detList.innerHTML = "";
            detList.appendChild(emptyState);
            emptyState.style.display = "block";
        }
        // 重置统计
        var dur = $("videoDuration"); if (dur) dur.textContent = "00:00";
        var fps = $("videoFps"); if (fps) fps.textContent = "0";
        var af = $("videoAnalyzedFrames"); if (af) af.textContent = "0";
        var ac = $("videoAlertFrames"); if (ac) ac.textContent = "0";
        // 重置时间线
        var markers = $("timelineMarkers");
        if (markers) markers.innerHTML = "";
        var tend = $("timelineEnd"); if (tend) tend.textContent = "0:00";

        if (btn && inp) {
            btn.onclick = function() { inp.value = ""; inp.click(); };
            inp.onchange = function(e) {
                if (e.target.files && e.target.files[0]) {
                    A.analyzeVid(e.target.files[0]);
                }
            };
        }
        var reb = $("videoReuploadBtn");
        if (reb) {
            reb.onclick = function() { if (inp) { inp.value = ""; inp.click(); } };
        }
    };
    
    A.analyzeVid = async function(file) {
        var prev = $("videoUploadPreview");
        var uc = document.querySelector("#videoUploadArea .upload-content");
        var prog = $("videoAnalyzeProgress");
        var vid = $("videoPreview");
        // 先用本地 Blob URL 让视频立即显示
        var videoUrl = URL.createObjectURL(file);
        if (vid) {
            vid.src = videoUrl;
            vid.load();
            vid.onloadeddata = function() {
                try { vid.currentTime = 0.01; } catch(e) {}
            };
        }
        if (uc) { uc.style.display = "none"; }
        if (prev) { prev.style.display = "block"; prev.style.width = "100%"; prev.style.height = "100%"; }
        if (prog) { prog.style.display = "flex"; }
        
        var scanOverlay = document.querySelector("#videoUploadPreview .preview-overlay");
        if (scanOverlay) { scanOverlay.style.display = "block"; }
        
        // 用于标记是否已切换到后端兼容视频（避免重复切换）
        var compatSwitched = false;
        
        // 开始新分析前清空旧结果
        var frameImg = $("videoFrameImage");
        if (frameImg) { frameImg.src = ""; frameImg.style.display = "none"; }
        var detList = $("videoDetectionList");
        if (detList) { detList.innerHTML = '<div class="empty-state"><p>分析中，请稍候...</p></div>'; }
        var emptyState = $("videoEmptyState");
        if (emptyState) { emptyState.style.display = "none"; }
        var markers = $("timelineMarkers");
        if (markers) { markers.innerHTML = ""; }
        // 重置统计
        var durEl = $("videoDuration"); if (durEl) durEl.textContent = "00:00";
        var fpsEl = $("videoFps"); if (fpsEl) fpsEl.textContent = "0";
        var af = $("videoAnalyzedFrames"); if (af) af.textContent = "0";
        var ac = $("videoAlertFrames"); if (ac) ac.textContent = "0";
        var tend = $("timelineEnd"); if (tend) tend.textContent = "0:00";

        var pc = $("videoProgressPercent");
        if (pc) { pc.textContent = "0%"; }
        var circle = $("videoProgressCircle");
        if (circle) { circle.style.strokeDashoffset = 283; }
        var label = $("videoProgressLabel");
        if (label) { label.textContent = "分析中..."; }
        
        var totalFrames = 0;
        var alertFrames = [];
        
        var fd = new FormData();
        fd.append("video", file);
        var intervalSelect = $("videoInterval");
        if (intervalSelect) {
            fd.append("interval", intervalSelect.value);
        }
        try {
            var resp = await fetch("/api/analyze-video", { method: "POST", body: fd });
            var result = await resp.json();
            
            if (result.status !== 'started') {
                A.msg(result.message || "视频分析失败");
                if (prog) { prog.style.display = "none"; }
                return;
            }
            
            var taskId = result.task_id;
            
            var pollInterval = setInterval(async function() {
                try {
                    var progressResp = await fetch("/api/video-progress/" + taskId);
                    var progress = await progressResp.json();
                    
                    if (progress.status === 'error') {
                        clearInterval(pollInterval);
                        A.msg(progress.message || "视频分析失败");
                        if (prog) { prog.style.display = "none"; }
                        return;
                    }
                    
                    if (progress.status === 'running' || progress.status === 'starting') {
                        // 后端转码完成后，切换到兼容视频以保障浏览器播放
                        if (!compatSwitched && progress.compat_video_url) {
                            compatSwitched = true;
                            var vEl = $("videoPreview");
                            if (vEl) {
                                var wasPaused = vEl.paused;
                                vEl.src = progress.compat_video_url;
                                vEl.load();
                                vEl.onloadeddata = function() {
                                    try { vEl.currentTime = 0.01; } catch(e) {}
                                    if (!wasPaused) { try { vEl.play(); } catch(e) {} }
                                };
                            }
                        }
                        
                        if (progress.total_frames) {
                            totalFrames = progress.total_frames;
                        }
                        
                        if (progress.current_frame && totalFrames > 0) {
                            var pct = Math.round((progress.current_frame / totalFrames) * 100);
                            if (pc) { pc.textContent = pct + "%"; }
                            if (circle) { circle.style.strokeDashoffset = 283 * (1 - progress.current_frame / totalFrames); }
                        }
                        
                        if (progress.processed_frames !== undefined) {
                            var af = $("videoAnalyzedFrames");
                            if (af) { af.textContent = progress.processed_frames; }
                        }
                        
                        if (progress.total_alerts !== undefined) {
                            var ac = $("videoAlertFrames");
                            if (ac) { ac.textContent = progress.total_alerts; }
                        }

                        if (progress.fps) {
                            var fpsEl = $("videoFps");
                            if (fpsEl) { fpsEl.textContent = Math.round(progress.fps); }
                        }
                        if (progress.duration !== undefined) {
                            var durEl = $("videoDuration");
                            if (durEl) {
                                var m = Math.floor(progress.duration / 60);
                                var s = Math.floor(progress.duration % 60);
                                durEl.textContent = (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
                            }
                        }
                        
                        if (progress.alert_frames) {
                            alertFrames = progress.alert_frames;
                        }
                    }
                    
                    if (progress.status === 'complete') {
                        clearInterval(pollInterval);
                        if (pc) { pc.textContent = "100%"; }
                        if (circle) { circle.style.strokeDashoffset = 0; }
                        
                        // 分析完成：隐藏扫描遮罩层，让视频正常显示
                        var scanOverlay = document.querySelector("#videoUploadPreview .preview-overlay");
                        if (scanOverlay) { scanOverlay.style.display = "none"; }
                        
                        if (progress.processed_frames !== undefined) {
                            var af = $("videoAnalyzedFrames");
                            if (af) { af.textContent = progress.processed_frames; }
                        }
                        
                        if (progress.total_alerts !== undefined) {
                            var ac = $("videoAlertFrames");
                            if (ac) { ac.textContent = progress.total_alerts; }
                        }

                        // 更新视频时长与FPS
                        if (progress.duration !== undefined) {
                            var durEl = $("videoDuration");
                            if (durEl) {
                                var m = Math.floor(progress.duration / 60);
                                var s = Math.floor(progress.duration % 60);
                                durEl.textContent = (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
                            }
                        }
                        if (progress.fps !== undefined) {
                            var fpsEl = $("videoFps");
                            if (fpsEl) { fpsEl.textContent = Math.round(progress.fps); }
                        }
                        
                        if (prog) { setTimeout(function() { prog.style.display = "none"; }, 1000); }
                        
                        A.msg("视频分析完成");
                        A.loadVideoResults(progress);
                    }
                } catch (e) {
                    console.error('Poll error:', e);
                }
            }, 500);
        } catch (e) {
            console.error('Video analysis error:', e);
            A.msg("视频分析失败: " + e.message);
            if (prog) { prog.style.display = "none"; }
        }
    };
    
    A.loadVideoResults = function(progress) {
        // 直接使用任务返回的帧详情渲染，避免与历史记录混在一起
        var details = (progress && progress.alert_frame_details) || [];
        var totalFrames = (progress && progress.total_frames) || 0;
        var fps = (progress && progress.fps) || 0;
        var detList = $("videoDetectionList");
        if (detList) {
            if (details.length === 0) {
                detList.innerHTML = "<div class=\"empty-state\"><p>暂无检测数据</p></div>";
            } else {
                var html = "";
                for (var i = 0; i < details.length; i++) {
                    var d = details[i];
                    var itemClass = d.is_safe ? "detection-item safe" : "detection-item alert";
                    var typeText = d.is_safe ? "安全" : ((d.violations && d.violations.length > 0) ? d.violations.join("、") : "违规");
                    var timeText = d.time ? (Math.floor(d.time / 60) + ":" + (d.time % 60 < 10 ? "0" : "") + Math.floor(d.time % 60)) : "";
                    html += "<div class=\"" + itemClass + "\" onclick=\"A.showVideoFrameByUrl('" + d.image_url + "')\">";
                    html += "<span class=\"det-type\">" + typeText + "</span>";
                    html += "<span class=\"det-info\">第" + d.frame_index + "帧 · " + timeText + "</span>";
                    html += "</div>";
                }
                detList.innerHTML = html;
            }
        }

        // 默认显示第一帧（安全帧或告警帧）
        if (details.length > 0) {
            var img = $("videoFrameImage");
            if (img) {
                img.style.display = "block";
                img.src = details[0].image_url + "?t=" + Date.now();
            }
            // 隐藏空状态
            var emptyState = $("videoEmptyState");
            if (emptyState) emptyState.style.display = "none";
        }

        A.renderTimeline(totalFrames, details, fps);
    };
    
    A.showVideoFrameByUrl = function(url) {
        var img = $("videoFrameImage");
        if (img && url) {
            img.style.display = "block";
            img.src = url + "?t=" + Date.now();
        }
    };
    
    A.showVideoFrame = function(imagePath) {
        var img = $("videoFrameImage");
        if (img && imagePath) {
            var fname = imagePath.replace(/\\/g, '/').split('/').pop();
            img.src = "/results/" + fname + "?t=" + Date.now();
        }
    };
    
    A.renderTimeline = function(totalFrames, details, fps) {
        var markers = $("timelineMarkers");
        var start = $("timelineStart");
        var end = $("timelineEnd");
        var realFps = fps || 30;
        var duration = totalFrames > 0 ? totalFrames / realFps : 0;

        if (markers) {
            markers.innerHTML = "";
            if (totalFrames > 0 && details && details.length > 0) {
                for (var i = 0; i < details.length; i++) {
                    var d = details[i];
                    var pos = (d.frame_index / totalFrames) * 100;
                    var dot = document.createElement("div");
                    dot.className = d.is_safe ? "timeline-marker safe-marker" : "timeline-marker alert-marker";
                    dot.style.left = pos + "%";
                    var label = d.is_safe ? "安全" : (d.violations || []).join("、");
                    var timeText = Math.floor(d.time/60) + ":" + (d.time%60<10?"0":"") + Math.floor(d.time%60);
                    dot.title = label + " · " + timeText;
                    (function(imgUrl) {
                        dot.onclick = function() {
                            A.showVideoFrameByUrl(imgUrl);
                        };
                    })(d.image_url);
                    markers.appendChild(dot);
                }
            }
        }
        if (start) start.textContent = "0:00";
        if (end) {
            var m = Math.floor(duration / 60);
            var s = Math.floor(duration % 60);
            end.textContent = m + ":" + (s < 10 ? "0" : "") + s;
        }
    };
    
    A.initCam = function() {
        A.cameras = [];
        A.selCam = null;
        A.sse = null;
        A.running = false;
        
        A.camFeed = $("cameraFeed");
        A.camStatus = $("cameraStatus");
        A.camTitle = $("cameraTitle");
        A.camStartBtn = $("cameraStartBtn");
        A.camStopBtn = $("cameraStopBtn");
        A.camName = $("cameraName");
        A.camUrl = $("cameraUrl");
        A.camUser = $("cameraUsername");
        A.camPass = $("cameraPassword");
        A.camInterval = $("cameraInterval");
        A.camSummary = $("cameraResultSummary");
        A.camDetList = $("cameraDetectionList");
        A.camAlerts = $("cameraAlerts");
        A.camList = $("cameraList");
        A.addForm = $("cameraAddForm");
        A.addBtn = $("addCameraBtn");
        A.subBtn = $("submitCameraBtn");
        A.canBtn = $("cancelCameraBtn");
        A.liveBadge = $("liveBadge");
        
        if (A.camStartBtn) { A.camStartBtn.onclick = function() { A.startCam(); }; }
        if (A.camStopBtn) { A.camStopBtn.onclick = function() { A.stopCam(); }; }
        var localQuickBtn = $("localCamQuickBtn");
        if (localQuickBtn) { localQuickBtn.onclick = function() { A.quickLocalCam(); }; }
        if (A.addBtn) { A.addBtn.onclick = function() { A.showAdd(); }; }
        if (A.subBtn) { A.subBtn.onclick = function() { A.addCam(); }; }
        if (A.canBtn) { A.canBtn.onclick = function() { A.hideAdd(); }; }
    };
    
    A.loadCams = async function() {
        try {
            var resp = await fetch("/api/cameras");
            var data = await resp.json();
            A.cameras = data.cameras || [];
            A.renderCams();
        } catch (e) {}
    };
    
    A.renderCams = function() {
        if (!A.camList) { return; }
        if (A.cameras.length === 0) {
            A.camList.innerHTML = "<div class=\"empty-state\"><p>+ 添加摄像头</p><p class=\"hint\">暂无摄像头</p></div>";
            return;
        }
        var html = "";
        for (var i = 0; i < A.cameras.length; i++) {
            var cam = A.cameras[i];
            var active = (A.selCam && A.selCam.id === cam.id) ? "active" : "";
            var online = cam.online ? "online" : "offline";
            var labels = { rtsp: "RTSP", usb: "USB", http_image: "HTTP", http_stream: "HTTP" };
            var label = labels[cam.type] || cam.type || "HTTP";
            html += "<div class=\"camera-item " + active + "\" data-id=\"" + cam.id + "\">";
            html += "<div class=\"camera-item-status " + online + "\"></div>";
            html += "<div class=\"camera-item-info\">";
            html += "<div class=\"camera-item-name\">" + (cam.name || "未命名") + "</div>";
            html += "<div class=\"camera-item-url\"><span class=\"camera-type-badge\">" + label + "</span>";
            if (cam.location) { html += " " + cam.location; }
            html += " " + (cam.url || "") + "</div></div>";
            html += "<div class=\"camera-item-actions\">";
            html += "<button class=\"camera-item-btn play\" onclick=\"app.selectCam(" + cam.id + ")\">\u25b6</button>";
            html += "<button class=\"camera-item-btn delete\" onclick=\"app.delCam(" + cam.id + ")\">\u00d7</button>";
            html += "</div></div>";
        }
        A.camList.innerHTML = html;
    };
    
    A.selectCam = function(id) {
        var cam = null;
        for (var i = 0; i < A.cameras.length; i++) {
            if (A.cameras[i].id === id) { cam = A.cameras[i]; break; }
        }
        if (!cam) { return; }
        A.selCam = cam;
        if (A.camTitle) { A.camTitle.textContent = cam.name || "摄像头"; }
        if (A.camStatus) {
            A.camStatus.innerHTML = "<span class=\"status-indicator\"></span><span class=\"status-text\">已选择: " + (cam.name || "摄像头") + "</span>";
        }
        if (A.camStartBtn) { A.camStartBtn.style.display = "inline-block"; }
        if (A.camStopBtn) { A.camStopBtn.style.display = "none"; }
    };
    
    A.quickLocalCam = async function() {
        if (A.running) { A.stopCam(); }
        if (A.addForm) { A.addForm.style.display = "none"; }
        if (A.addBtn) { A.addBtn.style.display = "flex"; }
        
        var localCam = null;
        for (var i = 0; i < A.cameras.length; i++) {
            if (A.cameras[i].url === "0" && A.cameras[i].type === "usb") {
                localCam = A.cameras[i];
                break;
            }
        }
        
        if (!localCam) {
            try {
                var resp = await fetch("/api/cameras", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ name: "本地摄像头", url: "0", type: "usb", username: "", password: "", location: "本机USB摄像头", interval: 0 })
                });
                var data = await resp.json();
                if (data.status !== "success") { A.msg(data.message || "添加本地摄像头失败"); return; }
                await A.loadCams();
                for (var i = 0; i < A.cameras.length; i++) {
                    if (A.cameras[i].id === data.id) { localCam = A.cameras[i]; break; }
                }
            } catch (e) { A.msg("添加本地摄像头失败"); return; }
        }
        
        if (!localCam) { A.msg("未找到本地摄像头"); return; }
        A.selCam = localCam;
        if (A.camTitle) { A.camTitle.textContent = localCam.name; }
        A.renderCams();
        await A.startCam();
    };
    
    A.startCam = async function() {
        if (!A.selCam) { A.msg("请先选择摄像头"); return; }
        if (A.camStartBtn) { A.camStartBtn.style.display = "none"; }
        if (A.camStopBtn) { A.camStopBtn.style.display = "inline-block"; }
        if (A.camStatus) { A.camStatus.innerHTML = "<span class=\"status-indicator active\"></span><span class=\"status-text\">正在连接...</span>"; }
        try {
            var resp = await fetch("/api/camera-start", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: A.selCam.id.toString() })
            });
            var data = await resp.json();
            if (data.status === "success") {
                if (A.camStatus) { A.camStatus.innerHTML = "<span class=\"status-indicator active\"></span><span class=\"status-text\">直播中</span>"; }
                if (A.camFeed) { A.camFeed.src = "/api/camera-feed?id=" + A.selCam.id; A.camFeed.style.display = "block"; }
                if (A.liveBadge) { A.liveBadge.style.display = "inline-flex"; }
                A.running = true;
                A.startSSE();
            } else {
                A.msg(data.message || "启动失败");
                if (A.camStartBtn) { A.camStartBtn.style.display = "inline-block"; }
                if (A.camStopBtn) { A.camStopBtn.style.display = "none"; }
                if (A.camStatus) { A.camStatus.innerHTML = "<span class=\"status-indicator\"></span><span class=\"status-text\">连接失败</span>"; }
            }
        } catch (e) {
            A.msg("连接失败");
            if (A.camStartBtn) { A.camStartBtn.style.display = "inline-block"; }
            if (A.camStopBtn) { A.camStopBtn.style.display = "none"; }
        }
    };
    
    A.stopCam = function() {
        if (A.selCam) {
            fetch("/api/camera-stop", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: A.selCam.id.toString() })
            });
        }
        if (A.camFeed) { A.camFeed.src = ""; A.camFeed.style.display = "none"; }
        if (A.camStartBtn) { A.camStartBtn.style.display = "inline-block"; }
        if (A.camStopBtn) { A.camStopBtn.style.display = "none"; }
        if (A.liveBadge) { A.liveBadge.style.display = "none"; }
        if (A.camStatus) { A.camStatus.innerHTML = "<span class=\"status-indicator\"></span><span class=\"status-text\">已停止</span>"; }
        A.running = false;
        if (A.sse) { A.sse.close(); A.sse = null; }
        // 停止监控时，立即停止所有播报
        A.stopBroadcastLoop();
        A.clearActiveViolations(A.selCam ? A.selCam.id : null);
    };
    
    A.startSSE = function() {
        if (A.sse) { A.sse.close(); }
        if (!A.selCam) { return; }
        A.sse = new EventSource("/api/camera-events?id=" + A.selCam.id);
        A.sse.onmessage = function(ev) {
            try {
                var d = JSON.parse(ev.data);
                if (d.type === "detection") {
                    A.updateRes(d.result);
                    if (d.alert) {
                        A.msg("告警: 检测到 " + d.result.alert_count + " 项违规");
                        // 检测到违规，更新最后违规时间，清除无违规定时器
                        A.lastViolationTime = Date.now();
                        if (A.noViolationCheckTimer) {
                            clearInterval(A.noViolationCheckTimer);
                            A.noViolationCheckTimer = null;
                        }
                        // 自动语音广播：提取违规类型并触发
                        if (A.autoBroadcastOn && d.result) {
                            var vtypes = [];
                            var vtMap = {
                                "未佩戴安全帽": "helmet",
                                "未穿反光衣": "vest",
                                "明火": "fire",
                                "烟雾": "smoke",
                                "危险边缘": "edge",
                                "电线/电缆": "wire",
                                "积水/油污": "water",
                                "梯子/高处": "ladder",
                                "脚手架": "scaffold"
                            };
                            if (d.result.safety_analysis && d.result.safety_analysis.violation_types) {
                                for (var i = 0; i < d.result.safety_analysis.violation_types.length; i++) {
                                    var vt = d.result.safety_analysis.violation_types[i];
                                    // 处理组合类型，如"未佩戴安全帽、未穿反光衣"
                                    var vtParts = vt.split("、");
                                    for (var p = 0; p < vtParts.length; p++) {
                                        var key = vtMap[vtParts[p]] || vtParts[p];
                                        if (key && A.BROADCAST_TEXT[key] && vtypes.indexOf(key) === -1) {
                                            vtypes.push(key);
                                        }
                                    }
                                }
                            }
                            if (d.result.detections) {
                                for (var i = 0; i < d.result.detections.length; i++) {
                                    var det = d.result.detections[i];
                                    if (!det.alert) { continue; }
                                    // 从 violation_boxes 提取
                                    var vboxes = det.violation_boxes || [];
                                    if (vboxes.length > 0) {
                                        for (var j = 0; j < vboxes.length; j++) {
                                            var vt = vboxes[j].type;
                                            if (vt === "no_helmet" && vtypes.indexOf("helmet") === -1) { vtypes.push("helmet"); }
                                            if (vt === "no_vest" && vtypes.indexOf("vest") === -1) { vtypes.push("vest"); }
                                        }
                                    }
                                    // 同时从 alert_type 提取（确保不遗漏）
                                    if (det.alert_type) {
                                        var alertTypes = det.alert_type.split("、");
                                        for (var k = 0; k < alertTypes.length; k++) {
                                            var key2 = vtMap[alertTypes[k]];
                                            if (key2 && vtypes.indexOf(key2) === -1) { vtypes.push(key2); }
                                        }
                                    }
                                    if (!vboxes.length && !det.alert_type) {
                                        var key3 = vtMap[det.label];
                                        if (key3 && vtypes.indexOf(key3) === -1) { vtypes.push(key3); }
                                    }
                                }
                            }
                            if (vtypes.length > 0) {
                                console.log("[播报] 提取到违规类型:", vtypes);
                                A.autoBroadcast(A.selCam ? A.selCam.id : null, vtypes);
                            }
                        }
                    } else {
                        // 无违规时检查是否有人，没人则立即停止播报
                        if (A.autoBroadcastOn && Object.keys(A.activeViolations).length > 0) {
                            var hasPerson = false;
                            if (d.result && d.result.detections) {
                                for (var i = 0; i < d.result.detections.length; i++) {
                                    if (d.result.detections[i].type === "person") {
                                        hasPerson = true;
                                        break;
                                    }
                                }
                            }
                            if (!hasPerson) {
                                // 没人了，立即停止播报
                                A.clearActiveViolations(A.selCam ? A.selCam.id : null);
                                if (A.noViolationCheckTimer) {
                                    clearInterval(A.noViolationCheckTimer);
                                    A.noViolationCheckTimer = null;
                                }
                                A.sentinelAddMsg("assistant",
                                    '<p>✅ <strong>镜头中已无人</strong>，停止循环播报。</p>',
                                    true);
                            } else {
                                // 有人但无违规，启动超时检查（连续5秒无违规才认为整改完成）
                                if (!A.noViolationCheckTimer) {
                                    A.noViolationCheckTimer = setInterval(function() {
                                        var elapsed = Date.now() - A.lastViolationTime;
                                        if (elapsed >= 5000) {
                                            A.clearActiveViolations(A.selCam ? A.selCam.id : null);
                                            if (A.noViolationCheckTimer) {
                                                clearInterval(A.noViolationCheckTimer);
                                                A.noViolationCheckTimer = null;
                                            }
                                            A.sentinelAddMsg("assistant",
                                                '<p>✅ <strong>违规已整改</strong>，停止循环播报。</p>',
                                                true);
                                        }
                                    }, 1000);
                                }
                            }
                        }
                    }
                } else if (d.type === "error") {
                    A.msg(d.message);
                    A.stopCam();
                }
            } catch (e) {}
        };
    };
    
    A.updateRes = function(r) {
        var dets = r.detections || [];
        var workers = r.workers || [];
        var alerts = 0;
        for (var i = 0; i < dets.length; i++) { if (dets[i].alert) { alerts++; } }
        var compliant = 0;
        var nonComp = 0;
        for (var i = 0; i < workers.length; i++) {
            if (workers[i].compliant) { compliant++; }
            else { nonComp++; }
        }
        
        if (A.camSummary) {
            A.camSummary.innerHTML = "<div class=\"summary-grid\">" +
                "<div class=\"summary-item\"><span class=\"summary-label\">检测目标</span><span class=\"summary-value\">" + dets.length + "</span></div>" +
                "<div class=\"summary-item\"><span class=\"summary-label\">工人数</span><span class=\"summary-value\">" + workers.length + "</span></div>" +
                "<div class=\"summary-item safe\"><span class=\"summary-label\">合规人员</span><span class=\"summary-value\">" + compliant + "</span></div>" +
                "<div class=\"summary-item " + (nonComp > 0 ? "found" : "safe") + "\"><span class=\"summary-label\">违规人员</span><span class=\"summary-value\">" + nonComp + "</span></div>" +
                "</div>";
        }
        if (A.camDetList) {
            if (dets.length === 0) {
                A.camDetList.innerHTML = "<div class=\"empty-state\"><p>暂无检测</p></div>";
            } else {
                var html = "";
                for (var i = 0; i < dets.length; i++) {
                    var d = dets[i];
                    html += "<div class=\"detection-item " + (d.alert ? "alert" : "safe") + "\">";
                    html += "<span>" + (d.label || d.type || "未知") + "</span>";
                    html += "<span>" + (d.confidence ? Math.round(d.confidence * 100) : "") + "%</span></div>";
                }
                A.camDetList.innerHTML = html;
            }
        }
    };
    
    A.showAdd = function() {
        if (A.addBtn) { A.addBtn.style.display = "none"; }
        if (A.addForm) { A.addForm.style.display = "block"; }
        if (A.camName) { A.camName.value = ""; }
        if (A.camUrl) { A.camUrl.value = ""; }
        if (A.camUser) { A.camUser.value = "admin"; }
        if (A.camPass) { A.camPass.value = ""; }
        if (A.camInterval) { A.camInterval.value = "2"; }
        var loc = $("cameraLocation");
        if (loc) { loc.value = ""; }
    };
    
    A.hideAdd = function() {
        if (A.addBtn) { A.addBtn.style.display = "flex"; }
        if (A.addForm) { A.addForm.style.display = "none"; }
        if (A.subBtn) {
            A.subBtn.textContent = "保存";
            A.subBtn.onclick = function() { A.addCam(); };
        }
    };
    
    A.addCam = async function() {
        var n = A.camName ? A.camName.value.trim() : "";
        var u = A.camUrl ? A.camUrl.value.trim() : "";
        var username = A.camUser ? A.camUser.value.trim() : "";
        var password = A.camPass ? A.camPass.value : "";
        var i = parseFloat(A.camInterval ? A.camInterval.value : 2);
        var l = ($("cameraLocation") && $("cameraLocation").value.trim()) || "";
        if (!n || !u) { A.msg("请填写摄像头名称和地址"); return; }
        var t = "http";
        if (u.indexOf("rtsp://") === 0 || u.indexOf("rtmp://") === 0) { t = "rtsp"; }
        else if (u === "0" || u === "1" || u === "2") { t = "usb"; }
        try {
            var resp = await fetch("/api/cameras", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name: n, url: u, type: t, username: username, password: password, location: l, interval: i })
            });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg("添加成功");
                A.hideAdd();
                A.loadCams();
            } else {
                A.msg(data.message || "添加失败");
            }
        } catch (e) {
            A.msg("添加失败");
        }
    };
    
    A.delCam = async function(id) {
        if (!confirm("Delete?")) { return; }
        if (A.selCam && A.selCam.id === id) { A.stopCam(); }
        try {
            var resp = await fetch("/api/cameras/" + id, { method: "DELETE" });
            var data = await resp.json();
            if (data.status === "success") {
                A.msg("Deleted");
                A.selCam = null;
                A.loadCams();
            } else {
                A.msg(data.message || "Failed");
            }
        } catch (e) {
            A.msg("Failed");
        }
    };
    
    A.loadDash = async function() {
        try {
            var resp = await fetch("/api/statistics");
            var data = await resp.json();
            if (data.status === "success") {
                // 更新顶部统计数字
                var statTotal = $("statTotal");
                if (statTotal) statTotal.textContent = data.total_images || 0;
                var statAlerts = $("statAlerts");
                if (statAlerts) statAlerts.textContent = data.total_alerts || 0;
                var statDetections = $("statDetections");
                if (statDetections) statDetections.textContent = data.total_detections || 0;
                var statToday = $("statToday");
                if (statToday) statToday.textContent = data.today_count || 0;

                // 绘制折线图 - 各类违规每日趋势对比
                var trend = data.daily_trend || [];
                var labels = [];
                var typeConfig = [
                    {key: 'helmet', label: '未佩戴安全帽', color: '#00f0ff'},
                    {key: 'vest', label: '未穿反光衣', color: '#00ff88'},
                    {key: 'fire', label: '明火', color: '#ff9500'},
                    {key: 'smoke', label: '烟雾', color: '#a78bfa'},
                    {key: 'intrusion', label: '区域入侵', color: '#ff5757'}
                ];
                var datasets = [];
                // 初始化labels
                for (var i = 0; i < trend.length; i++) {
                    labels.push(trend[i].label || "");
                }
                // 构建每个类型的数据集
                for (var ti = 0; ti < typeConfig.length; ti++) {
                    var tc = typeConfig[ti];
                    var tdata = [];
                    var hasData = false;
                    for (var i = 0; i < trend.length; i++) {
                        var v = trend[i][tc.key] || 0;
                        tdata.push(v);
                        if (v > 0) hasData = true;
                    }
                    // 只显示有数据的类型，避免图例太多干扰
                    if (hasData || ti < 2) {
                        datasets.push({
                            label: tc.label,
                            data: tdata,
                            borderColor: tc.color,
                            backgroundColor: tc.color + '1a',
                            borderWidth: 2.5,
                            fill: false,
                            tension: 0.3,
                            pointBackgroundColor: tc.color,
                            pointBorderColor: '#fff',
                            pointBorderWidth: 1,
                            pointRadius: 5,
                            pointHoverRadius: 7
                        });
                    }
                }
                
                var ctx = document.getElementById("detectionChart");
                if (ctx) {
                    // 销毁旧图表
                    if (A._trendChart) { A._trendChart.destroy(); }
                    if (window.Chart) {
                        A._trendChart = new Chart(ctx, {
                            type: 'line',
                            data: {
                                labels: labels,
                                datasets: datasets
                            },
                            options: {
                                responsive: true,
                                maintainAspectRatio: false,
                                plugins: {
                                    legend: {
                                        position: 'top',
                                        labels: { 
                                            color: '#8cc8e0', 
                                            font: { size: 12 }, 
                                            usePointStyle: true, 
                                            padding: 20,
                                            boxWidth: 8
                                        }
                                    },
                                    tooltip: {
                                        mode: 'index',
                                        intersect: false,
                                        backgroundColor: 'rgba(10, 25, 47, 0.95)',
                                        titleColor: '#fff',
                                        bodyColor: '#8cc8e0',
                                        borderColor: '#00f0ff',
                                        borderWidth: 1
                                    }
                                },
                                scales: {
                                    x: {
                                        grid: { color: 'rgba(0, 240, 255, 0.06)' },
                                        ticks: { color: '#5a8aa8', font: { size: 12 } }
                                    },
                                    y: {
                                        beginAtZero: true,
                                        grid: { color: 'rgba(0, 240, 255, 0.06)' },
                                        ticks: { color: '#5a8aa8', font: { size: 12 }, precision: 0, stepSize: 1 }
                                    }
                                }
                            }
                        });
                    }
                }
                
                var total = data.total_images || 0;
                var alerts = data.total_alerts || 0;
                var complianceRate = total > 0 ? Math.max(0, 100 - (alerts / total) * 50) : 100;
                
                var scoreLevel = 'A';
                if (complianceRate < 60) scoreLevel = 'D';
                else if (complianceRate < 80) scoreLevel = 'C';
                else if (complianceRate < 95) scoreLevel = 'B';
                
                var scoreTotal = $("scoreTotal");
                if (scoreTotal) { scoreTotal.textContent = scoreLevel; }
                
                var scoreValue = document.querySelector('.score-value');
                if (scoreValue) { scoreValue.textContent = scoreLevel; }
                
                var scoreCircle = $("scoreCircle");
                if (scoreCircle) {
                    var circumference = 2 * Math.PI * 85;
                    var offset = circumference - (complianceRate / 100) * circumference;
                    scoreCircle.style.strokeDashoffset = offset;
                }
                
                var scoreIssues = $("scoreIssues");
                if (scoreIssues) { scoreIssues.textContent = total; }
                
                var scoreCompliance = $("scoreCompliance");
                if (scoreCompliance) {
                    scoreCompliance.textContent = Math.round(complianceRate) + '%';
                }
                
                var catStats = $("categoryStats");
                if (catStats && data.category_stats) {
                    var cats = data.category_stats;
                    var totalCats = 0;
                    // 先计算总数
                    for (var k in cats) { totalCats += cats[k].count || 0; }
                    var items = [
                        {key: 'helmet', label: '未佩戴安全帽', color: '#00f0ff'},
                        {key: 'vest', label: '未穿反光衣', color: '#00ff88'},
                        {key: 'fire', label: '明火', color: '#ff9500'},
                        {key: 'smoke', label: '烟雾', color: '#a78bfa'},
                        {key: 'intrusion', label: '区域入侵', color: '#ff5757'}
                    ];
                    var html = "<div style=\"display:flex;flex-direction:column;gap:14px;\">";
                    for (var ii = 0; ii < items.length; ii++) {
                        var item = items[ii];
                        var count = cats[item.key] ? (cats[item.key].count || 0) : 0;
                        var percent = totalCats > 0 ? Math.round((count / totalCats) * 100) : 0;
                        html += "<div class=\"cat-stat-row\">" +
                            "<div style=\"display:flex;justify-content:space-between;margin-bottom:4px;\">" +
                            "<span style=\"color:#8cc8e0;font-size:13px;\">" + item.label + "</span>" +
                            "<strong style=\"color:#fff;font-size:13px;\">" + count + "</strong>" +
                            "</div>" +
                            "<div style=\"height:6px;background:rgba(255,255,255,0.08);border-radius:3px;overflow:hidden;\">" +
                            "<div style=\"height:100%;width:" + percent + "%;background:" + item.color + ";border-radius:3px;transition:width 0.5s ease;\"></div>" +
                            "</div>" +
                            "</div>";
                    }
                    html += "</div>";
                    catStats.innerHTML = html;
                }
            }
        } catch (e) { console.error("Load dashboard error:", e); }
    };
    
    A.loadVio = async function() {
        try {
            var resp = await fetch("/api/violation-records?limit=200");
            var data = await resp.json();
            var list = $("violationSidebarList");
            if (!list) { return; }
            var recs = data.records || [];
            if (recs.length === 0) {
                list.innerHTML = "<div class='empty-state'><p>暂无违规记录</p></div>";
                var det0 = $("violationDetail");
                if (det0) { det0.innerHTML = "<div class='detail-empty'><svg viewBox='0 0 64 64' width='64' height='64'><path d='M14 10h28l12 12v32a4 4 0 0 1-4 4H14a4 4 0 0 1-4-4V14a4 4 0 0 1 4-4z' fill='none' stroke='rgba(0,240,255,0.3)' stroke-width='2'/><polyline points='42 10 42 22 54 22' fill='none' stroke='rgba(0,240,255,0.3)' stroke-width='2'/><line x1='22' y1='34' x2='42' y2='34' stroke='rgba(0,240,255,0.3)' stroke-width='2'/><line x1='22' y1='42' x2='42' y2='42' stroke='rgba(0,240,255,0.3)' stroke-width='2'/></svg><p>选择左侧违规记录查看详情</p></div>"; }
                return;
            }
            var statusFilter = $("violationStatusFilter");
            var severityFilter = $("violationSeverityFilter");
            var sf = statusFilter ? statusFilter.value : "";
            var svf = severityFilter ? severityFilter.value : "";
            var filtered = recs.filter(function(r) {
                if (sf && r.status !== sf) return false;
                if (svf && r.severity !== svf) return false;
                return true;
            });
            var groups = {};
            for (var i = 0; i < filtered.length; i++) {
                var r0 = filtered[i];
                var ts = r0.created_at || "";
                var dateKey = ts.length >= 10 ? ts.substring(0, 10) : "未知日期";
                if (!groups[dateKey]) { groups[dateKey] = []; }
                groups[dateKey].push(r0);
            }
            var dateKeys = Object.keys(groups).sort().reverse();
            var html = "";
            for (var gi = 0; gi < dateKeys.length; gi++) {
                var dk = dateKeys[gi];
                var items = groups[dk];
                var pendingCount = 0;
                var highCount = 0;
                for (var ji = 0; ji < items.length; ji++) {
                    if (items[ji].status !== "resolved") pendingCount++;
                    if (items[ji].severity === "high") highCount++;
                }
                var today = new Date();
                var todayStr = today.getFullYear() + "-" + String(today.getMonth()+1).padStart(2,'0') + "-" + String(today.getDate()).padStart(2,'0');
                var label = dk === todayStr ? "今天 (" + dk + ")" : dk;
                html += "<div class='sidebar-date-group'>";
                html += "<div class='sidebar-date-header' data-group='vio-" + gi + "'>";
                html += "<span class='date-arrow'>▼</span>";
                html += "<span>" + label + "</span>";
                var badgeParts = [];
                badgeParts.push(items.length + "条");
                if (pendingCount > 0) badgeParts.push("<span style='color:#ef4444;'>待整改" + pendingCount + "</span>");
                if (highCount > 0) badgeParts.push("<span style='color:#f59e0b;'>高风险" + highCount + "</span>");
                html += "<span class='date-count'>" + badgeParts.join(" · ") + "</span>";
                html += "</div>";
                html += "<div class='sidebar-items' data-group-body='vio-" + gi + "'>";
                for (var ri = 0; ri < items.length; ri++) {
                    var r = items[ri];
                    var imgUrl = "";
                    var rawImgPath = r.image_path || r.img_filename || "";
                    var hasBbox = !!r.bbox;
                    if (hasBbox) {
                        imgUrl = "/api/violation-records/" + r.id + "/zoom-image?t=" + Date.now();
                    } else if (rawImgPath) {
                        var fname = rawImgPath.split("/").pop().split("\\").pop();
                        imgUrl = "/results/" + encodeURIComponent(fname);
                    }
                    var statusText = r.status === "resolved" ? "已整改" : "待整改";
                    var statusCls = r.status === "resolved" ? "resolved" : "pending";
                    var sevCls = r.severity === "high" ? "high" : (r.severity === "medium" ? "medium" : "low");
                    var sevText = r.severity === "high" ? "高风险" : (r.severity === "medium" ? "中风险" : "低风险");
                    var timeOnly = r.created_at ? r.created_at.substring(11, 19) : "";
                    var activeCls = (A.selectedVioId == r.id) ? " active" : "";
                    var vioType = r.violation_type || "未知违规";
                    var titleTxt = vioType.length > 16 ? vioType.substring(0, 16) + "..." : vioType;
                    var rawIdx = recs.indexOf(r);
                    html += "<div class='sidebar-item" + activeCls + "' data-vio-id='" + r.id + "' data-raw-idx='" + rawIdx + "'>";
                    if (imgUrl) {
                        html += "<img class='sidebar-item-thumb' src='" + imgUrl + "' alt='违规图' />";
                    } else {
                        html += "<div class='sidebar-item-thumb-placeholder'><svg viewBox='0 0 24 24' width='20' height='20'><path d='M12 2L2 22h20L12 2z' fill='none' stroke='currentColor' stroke-width='1.5'/><line x1='12' y1='9' x2='12' y2='14' stroke='currentColor' stroke-width='1.5'/><circle cx='12' cy='17' r='1' fill='currentColor'/></svg></div>";
                    }
                    html += "<div class='sidebar-item-info'>";
                    html += "<div class='sidebar-item-title'>" + titleTxt + "</div>";
                    html += "<div class='sidebar-item-meta'>";
                    html += "<span class='sidebar-badge " + sevCls + "'>" + sevText + "</span>";
                    html += "<span class='sidebar-badge " + statusCls + "'>" + statusText + "</span>";
                    html += "<span class='sidebar-item-time'>" + timeOnly + "</span>";
                    html += "</div></div></div>";
                }
                html += "</div></div>";
            }
            list.innerHTML = html;
            var dateHeaders = list.querySelectorAll(".sidebar-date-header");
            for (var dh = 0; dh < dateHeaders.length; dh++) {
                dateHeaders[dh].addEventListener("click", function(e) {
                    if (e.target.closest(".sidebar-item")) { return; }
                    this.classList.toggle("collapsed");
                });
            }
            var sidebarItems = list.querySelectorAll(".sidebar-item[data-vio-id]");
            for (var si = 0; si < sidebarItems.length; si++) {
                sidebarItems[si].addEventListener("click", function() {
                    var vid = parseInt(this.getAttribute("data-vio-id"));
                    var rawIdx = parseInt(this.getAttribute("data-raw-idx"));
                    var recData = recs[rawIdx];
                    A.selectedVioId = vid;
                    var all = list.querySelectorAll(".sidebar-item");
                    for (var a = 0; a < all.length; a++) { all[a].classList.remove("active"); }
                    this.classList.add("active");
                    A.showViolationDetail(recData);
                });
            }
            if (A.selectedVioId) {
                var selItem = list.querySelector(".sidebar-item[data-vio-id='" + A.selectedVioId + "']");
                if (selItem) { selItem.click(); }
            }
        } catch (e) { console.error("Load violations error:", e); }
    };

    A.showViolationDetail = function(r) {
        var detail = $("violationDetail");
        if (!detail || !r) { return; }
        var imgUrl = "";
        var rawImgPath = r.image_path || r.img_filename || "";
        var hasBbox = !!r.bbox;
        if (hasBbox) {
            imgUrl = "/api/violation-records/" + r.id + "/zoom-image?t=" + Date.now();
        } else if (rawImgPath) {
            var fname = rawImgPath.split("/").pop().split("\\").pop();
            imgUrl = "/results/" + encodeURIComponent(fname);
        }
        var statusText = r.status === "resolved" ? "已整改" : "待整改";
        var statusCls = r.status === "resolved" ? "resolved" : "pending";
        var sevCls = r.severity === "high" ? "high" : (r.severity === "medium" ? "medium" : "low");
        var sevText = r.severity === "high" ? "高风险" : (r.severity === "medium" ? "中风险" : "低风险");
        var timeOnly = r.created_at ? r.created_at.substring(11, 19) : "";
        var dateOnly = r.created_at ? r.created_at.substring(0, 10) : "";
        var location = r.location || r.camera_name || "未指定";
        var correctionNote = r.correction_note || "";
        var resolvedAt = r.resolved_at || "";

        var html = '<div class="detail-header">';
        html += '<div class="detail-title-area">';
        html += '<h3>' + (r.violation_type || "违规记录") + '</h3>';
        html += '<div class="detail-meta-row">';
        html += '<span>📅 ' + dateOnly + ' ' + timeOnly + '</span>';
        html += '<span>📍 ' + location + '</span>';
        html += '</div></div>';
        html += '<div class="detail-badges">';
        html += '<span class="sidebar-badge ' + sevCls + '" style="font-size:12px;padding:4px 10px;">' + sevText + '</span>';
        html += '<span class="sidebar-badge ' + statusCls + '" style="font-size:12px;padding:4px 10px;">' + statusText + '</span>';
        html += '</div></div>';

        if (imgUrl) {
            html += '<div class="detail-image-section"><img src="' + imgUrl + '" alt="违规图片" /></div>';
        }

        html += '<div class="detail-section-title">违规信息</div>';
        html += '<div class="detail-info-grid">';
        html += '<div class="detail-info-card"><div class="info-label">违规类型</div><div class="info-value">' + (r.violation_type || "未知") + '</div></div>';
        html += '<div class="detail-info-card"><div class="info-label">风险等级</div><div class="info-value" style="color:' + (r.severity === 'high' ? '#ef4444' : r.severity === 'medium' ? '#f59e0b' : '#22c55e') + ';">' + sevText + '</div></div>';
        html += '<div class="detail-info-card"><div class="info-label">整改状态</div><div class="info-value" style="color:' + (r.status === 'resolved' ? '#22c55e' : '#ef4444') + ';">' + statusText + '</div></div>';
        html += '<div class="detail-info-card"><div class="info-label">检测位置</div><div class="info-value" style="font-size:14px;">' + location + '</div></div>';
        html += '<div class="detail-info-card"><div class="info-label">检测时间</div><div class="info-value" style="font-size:14px;">' + (r.created_at || "-") + '</div></div>';
        if (resolvedAt) {
            html += '<div class="detail-info-card"><div class="info-label">整改时间</div><div class="info-value" style="font-size:14px;color:#22c55e;">' + resolvedAt + '</div></div>';
        }
        if (r.confidence) {
            var conf = Math.round((r.confidence || 0) * 100);
            html += '<div class="detail-info-card"><div class="info-label">置信度</div><div class="info-value">' + conf + '%</div></div>';
        }
        html += '</div>';

        if (r.description) {
            html += '<div class="detail-section-title">违规描述</div>';
            html += '<div class="detail-info-card"><div class="info-value" style="font-size:13px;font-weight:400;line-height:1.6;">' + r.description + '</div></div>';
        }

        if (correctionNote) {
            html += '<div class="detail-section-title">整改备注</div>';
            html += '<div class="detail-info-card"><div class="info-value" style="font-size:13px;font-weight:400;line-height:1.6;color:#22c55e;">' + correctionNote + '</div></div>';
        }

        html += '<div class="detail-actions-row">';
        html += '<button class="notice-export" data-format="pdf" data-id="' + r.id + '">导出PDF整改单</button>';
        html += '<button class="notice-export" data-format="docx" data-id="' + r.id + '">导出Word整改单</button>';
        if (r.status !== "resolved") {
            html += '<button class="resolve-btn" data-id="' + r.id + '">标记整改完成</button>';
        }
        html += '</div>';

        detail.innerHTML = html;

        var resolveBtn = detail.querySelector(".resolve-btn");
        if (resolveBtn) {
            resolveBtn.addEventListener("click", function() {
                var rid = this.getAttribute("data-id");
                A.resolveViolation(rid);
            });
        }
    };
    
    A.resolveViolation = async function(id) {
        try {
            var response = await fetch("/api/violation-records/" + id + "/resolve", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ correction_note: "已完成整改" })
            });
            var result = await response.json();
            if (result.status === "success") {
                A.msg("整改完成");
                A.loadVio();
            } else {
                A.msg(result.message || "操作失败");
            }
        } catch (e) {
            console.error("Resolve violation error:", e);
            A.msg("操作失败");
        }
    };

    A.showViolationZoomImage = function(recordId, violationType) {
        var overlay = document.createElement("div");
        overlay.className = "zoom-modal-overlay";
        overlay.innerHTML = '<div class="zoom-modal-content">' +
            '<button class="zoom-modal-close" title="关闭">&times;</button>' +
            '<img src="/api/violation-records/' + recordId + '/zoom-image?t=' + Date.now() + '" alt="违规局部放大图" />' +
            '<div class="zoom-modal-caption">' + (violationType || "违规抓拍") + '</div>' +
            '</div>';
        document.body.appendChild(overlay);

        var close = function() { overlay.remove(); };
        overlay.querySelector(".zoom-modal-close").addEventListener("click", close);
        overlay.addEventListener("click", function(e) {
            if (e.target === overlay) close();
        });
        document.addEventListener("keydown", function escHandler(e) {
            if (e.key === "Escape") { close(); document.removeEventListener("keydown", escHandler); }
        });
    };

    A.showPasswordModal = function(callback) {
        var modal = document.createElement("div");
        modal.id = "passwordModal";
        modal.style.cssText = "position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,0.6);display:flex;align-items:center;justify-content:center;z-index:9999;backdrop-filter:blur(4px);";
        
        var content = document.createElement("div");
        content.style.cssText = "background:#1a1a2e;width:360px;border-radius:16px;padding:28px;box-shadow:0 20px 60px rgba(0,0,0,0.5);animation:modalIn 0.3s ease;";
        
        var title = document.createElement("h3");
        title.textContent = "管理员验证";
        title.style.cssText = "color:#fff;font-size:18px;font-weight:600;margin:0 0 8px 0;";
        
        var desc = document.createElement("p");
        desc.textContent = "请输入管理员密码以确认清除操作";
        desc.style.cssText = "color:#8892a6;font-size:13px;margin:0 0 20px 0;";
        
        var input = document.createElement("input");
        input.type = "password";
        input.placeholder = "请输入密码";
        input.style.cssText = "width:100%;padding:12px 16px;background:#16213e;border:1px solid #3d4f6b;border-radius:10px;color:#fff;font-size:14px;outline:none;margin-bottom:16px;box-sizing:border-box;";
        
        var btnRow = document.createElement("div");
        btnRow.style.cssText = "display:flex;gap:12px;";
        
        var cancelBtn = document.createElement("button");
        cancelBtn.textContent = "取消";
        cancelBtn.style.cssText = "flex:1;padding:12px;background:#2d3748;color:#a0aec0;border:none;border-radius:10px;font-size:14px;font-weight:500;cursor:pointer;transition:background 0.2s;";
        
        var confirmBtn = document.createElement("button");
        confirmBtn.textContent = "确认清除";
        confirmBtn.style.cssText = "flex:1;padding:12px;background:linear-gradient(135deg, #ff4757 0%, #ff6b81 100%);color:#fff;border:none;border-radius:10px;font-size:14px;font-weight:600;cursor:pointer;transition:transform 0.2s;box-shadow:0 4px 15px rgba(255,71,87,0.3);";
        
        btnRow.appendChild(cancelBtn);
        btnRow.appendChild(confirmBtn);
        content.appendChild(title);
        content.appendChild(desc);
        content.appendChild(input);
        content.appendChild(btnRow);
        modal.appendChild(content);
        document.body.appendChild(modal);
        
        var style = document.createElement("style");
        style.textContent = "@keyframes modalIn {from{opacity:0;transform:scale(0.9);}to{opacity:1;transform:scale(1);}}";
        document.head.appendChild(style);
        
        var close = function() {
            modal.remove();
            style.remove();
        };
        
        cancelBtn.addEventListener("click", close);
        modal.addEventListener("click", function(e) {
            if (e.target === modal) close();
        });
        
        confirmBtn.addEventListener("click", function() {
            var password = input.value.trim();
            if (!password) {
                A.msg("请输入密码");
                return;
            }
            close();
            callback(password);
        });
        
        input.addEventListener("keydown", function(e) {
            if (e.key === "Enter") confirmBtn.click();
        });
        
        setTimeout(function() { input.focus(); }, 100);
    };
    
    A.clearViolations = async function() {
        A.showPasswordModal(async function(password) {
            try {
                var response = await fetch("/api/violation-records/clear", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ password: password })
                });
                var result = await response.json();
                if (result.status === "success") {
                    A.msg(result.message);
                    A.loadVio();
                } else {
                    A.msg(result.message || "操作失败");
                }
            } catch (e) {
                console.error("Clear violations error:", e);
                A.msg("操作失败");
            }
        });
    };
    
    // ===== AI哨兵 智能体 =====
    A.sentinelVoiceOn = false;
    A.sentinelBusy = false;
    A.sentinelHistory = [];
    A.sentinelConversations = [];  // 会话列表
    A.sentinelCurrentConvId = null;  // 当前会话ID
    // ===== 自动语音广播 =====
    A.autoBroadcastOn = false;          // 自动广播开关
    A.broadcastCooldown = {};           // 去重缓存: { camId_type: timestamp }
    A.broadcastCooldownMs = 10 * 1000;  // 10秒去重
    // ===== 循环播放（违规未整改持续播报） =====
    A.broadcastLoopTimer = null;        // 循环播报定时器
    A.broadcastLoopInterval = 0;        // 循环间隔0秒=连续播放
    A.broadcastLoopUtter = null;        // 当前播报的语音对象
    A.activeViolations = {};            // 当前活跃违规 { camId_type: text }
    A.lastViolationTime = 0;            // 最后一次检测到违规的时间
    A.noViolationStopMs = 30 * 1000;    // 30秒无违规才认为已整改
    A.noViolationCheckTimer = null;     // 无违规检查定时器
    // ===== 消息自动轮播 =====
    A.msgScrollTimer = null;            // 消息自动滚动定时器
    A.msgScrollPaused = false;          // 轮播是否暂停
    // ===== 记录详情选中状态 =====
    A.selectedVioId = null;
    A.selectedHistoryId = null;

    A.initSentinel = function() {
        var form = $("sentinelForm");
        var input = $("sentinelInput");
        var sendBtn = $("sentinelSendBtn");
        var voiceBtn = $("sentinelVoiceBtn");
        var quickActionsContainer = $("quickActions");
        var msgBox = $("sentinelMessages");
        var msgContainer = document.querySelector(".chat-messages-container");
        var sidebar = $("sentinelSidebar");
        var sidebarToggle = $("sidebarToggleBtn");
        var sidebarExpand = $("sidebarExpandBtn");

        if (!form || !input) { return; }

        // 快捷推荐按钮配置库
        var quickActionPool = [
            { text: "天气查询", q: "今天工地天气怎么样？", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><circle cx="12" cy="12" r="5" fill="none" stroke="currentColor" stroke-width="2"/><line x1="12" y1="1" x2="12" y2="3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="12" y1="21" x2="12" y2="23" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="1" y1="12" x2="3" y2="12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="21" y1="12" x2="23" y2="12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "开启广播", q: "开启自动广播", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M3 9v6h4l5 5V4L7 9H3z" fill="currentColor"/><path d="M16 8a5 5 0 0 1 0 8" fill="none" stroke="currentColor" stroke-width="2"/></svg>' },
            { text: "安全规范", q: "安全帽佩戴要求", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="7" r="4" fill="none" stroke="currentColor" stroke-width="2"/></svg>' },
            { text: "关闭广播", q: "关闭自动广播", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M11 5L6 9H2v6h4l5 4V5z" fill="currentColor"/><line x1="23" y1="9" x2="17" y2="15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="17" y1="9" x2="23" y2="15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "高空作业", q: "高空作业安全注意事项", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><rect x="4" y="4" width="16" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M9 9v6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M15 9v6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M9 12h6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "用电安全", q: "工地用电安全规范", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>' },
            { text: "防火安全", q: "施工现场防火要求", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M12 2c0 5-3 7-3 10a3 3 0 0 0 6 0c0-3-3-5-3-10z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 22a6 6 0 0 0 6-6c0-2-1.5-3.5-3-5-.5 2-2 3-3 3s-2.5-1-3-3c-1.5 1.5-3 3-3 5a6 6 0 0 0 6 6z" fill="none" stroke="currentColor" stroke-width="2"/></svg>' },
            { text: "隐患排查", q: "常见安全隐患有哪些", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><circle cx="11" cy="11" r="8" fill="none" stroke="currentColor" stroke-width="2"/><line x1="21" y1="21" x2="16.65" y2="16.65" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "急救知识", q: "工地急救常识", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><rect x="3" y="3" width="18" height="18" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><line x1="12" y1="8" x2="12" y2="16" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="8" y1="12" x2="16" y2="12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "整改通知", q: "帮我写一份整改通知单", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" fill="none" stroke="currentColor" stroke-width="2"/><polyline points="14 2 14 8 20 8" fill="none" stroke="currentColor" stroke-width="2"/><line x1="16" y1="13" x2="8" y2="13" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="16" y1="17" x2="8" y2="17" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><polyline points="10 9 9 9 8 9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' },
            { text: "聊聊天", q: "今天工作好累，给我讲个笑话吧", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 14s1.5 2 4 2 4-2 4-2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="9" y1="9" x2="9.01" y2="9" stroke="currentColor" stroke-width="3" stroke-linecap="round"/><line x1="15" y1="9" x2="15.01" y2="9" stroke="currentColor" stroke-width="3" stroke-linecap="round"/></svg>' },
            { text: "写广播稿", q: "未戴安全帽，帮我写一份语音广播稿", icon: '<svg viewBox="0 0 24 24" width="14" height="14"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M19 10v2a7 7 0 0 1-14 0v-2" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><line x1="12" y1="19" x2="12" y2="23" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>' }
        ];

        // 随机生成快捷按钮
        function renderRandomQuickActions() {
            if (!quickActionsContainer) { return; }
            quickActionsContainer.innerHTML = "";
            var shuffled = quickActionPool.slice().sort(function() { return 0.5 - Math.random(); });
            var selected = shuffled.slice(0, 3);
            for (var i = 0; i < selected.length; i++) {
                var item = selected[i];
                var btn = document.createElement("button");
                btn.className = "quick-action-btn";
                btn.setAttribute("data-q", item.q);
                btn.innerHTML = item.icon + " " + item.text;
                btn.addEventListener("click", function() {
                    var q = this.getAttribute("data-q");
                    if (q) { A.sentinelSend(q); }
                });
                quickActionsContainer.appendChild(btn);
            }
        }
        renderRandomQuickActions();

        // 侧边栏收起/展开功能
        if (sidebarToggle && sidebar && sidebarExpand) {
            sidebarToggle.addEventListener("click", function() {
                sidebar.classList.add("collapsed");
                sidebarExpand.style.display = "flex";
            });
            sidebarExpand.addEventListener("click", function() {
                sidebar.classList.remove("collapsed");
                sidebarExpand.style.display = "none";
            });
        }

        // 侧边栏菜单项功能
        var menuChat = $("menuChat");
        var menuBroadcast = $("menuBroadcast");
        var menuHistory = $("menuHistory");
        var menuItems = [menuChat, menuBroadcast, menuHistory];
        var sidebarHistory = document.querySelector(".sidebar-history");
        var sidebarDivider = document.querySelector(".sidebar-divider");

        function setActiveMenuItem(activeItem) {
            for (var i = 0; i < menuItems.length; i++) {
                if (menuItems[i]) {
                    menuItems[i].classList.remove("active");
                }
            }
            if (activeItem) {
                activeItem.classList.add("active");
            }
        }

        if (menuChat) {
            menuChat.addEventListener("click", function() {
                setActiveMenuItem(menuChat);
                if (sidebarHistory) sidebarHistory.style.display = "flex";
                if (sidebarDivider) sidebarDivider.style.display = "block";
                A.msg("智能对话模式");
            });
        }

        if (menuBroadcast) {
            menuBroadcast.addEventListener("click", function() {
                setActiveMenuItem(menuBroadcast);
                A.sentinelSend("开启自动广播");
            });
        }

        if (menuHistory) {
            menuHistory.addEventListener("click", function() {
                setActiveMenuItem(menuHistory);
                A.msg("历史对话列表已在下方显示");
            });
        }

        // textarea自动高度调整
        function autoResizeTextarea() {
            input.style.height = "auto";
            input.style.height = Math.min(input.scrollHeight, 200) + "px";
        }
        input.addEventListener("input", autoResizeTextarea);
        autoResizeTextarea();
        input.addEventListener("keydown", function(e) {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                form.dispatchEvent(new Event("submit"));
            }
        });

        A.sentinelSetStatus = function(state, text) {
            var dot = $("sentinelStatusDot");
            var txt = $("sentinelStatusText");
            if (dot) {
                dot.classList.remove("thinking", "error");
                if (state === "thinking") { dot.classList.add("thinking"); }
                else if (state === "error") { dot.classList.add("error"); }
            }
            if (txt && text) { txt.textContent = text; }
        };

        A.sentinelAddMsg = function(role, content, isHtml) {
            var box = $("sentinelMessages");
            if (!box) { return null; }
            var wrap = document.createElement("div");
            wrap.className = "sentinel-msg " + (role === "user" ? "user" : "assistant");
            var avatar = document.createElement("div");
            avatar.className = "msg-avatar";
            if (role === "user") {
                avatar.innerHTML = '<svg viewBox="0 0 40 40" width="40" height="40"><circle cx="20" cy="20" r="16" fill="none" stroke="#a855f7" stroke-width="2"/><circle cx="20" cy="15" r="5" fill="#a855f7" opacity="0.8"/><path d="M10 30 Q20 22 30 30" fill="none" stroke="#a855f7" stroke-width="2" stroke-linecap="round"/></svg>';
            } else {
                avatar.innerHTML = '<svg viewBox="0 0 40 40" width="40" height="40"><polygon points="20,4 36,14 36,26 20,36 4,26 4,14" fill="none" stroke="#00f0ff" stroke-width="2"/><circle cx="20" cy="20" r="6" fill="none" stroke="#00f0ff" stroke-width="2"/><line x1="20" y1="14" x2="20" y2="26" stroke="#00f0ff" stroke-width="1.5"/><line x1="14" y1="20" x2="26" y2="20" stroke="#00f0ff" stroke-width="1.5"/></svg>';
            }
            var bubble = document.createElement("div");
            bubble.className = "msg-bubble";
            if (isHtml) {
                bubble.innerHTML = content;
            } else {
                bubble.textContent = content;
            }
            wrap.appendChild(avatar);
            wrap.appendChild(bubble);
            box.appendChild(wrap);
            // 滚动到底部
            if (msgContainer) {
                setTimeout(function() {
                    msgContainer.scrollTop = msgContainer.scrollHeight;
                }, 10);
            }
            return bubble;
        };

        // 渲染侧边栏历史对话列表
        A.sentinelRenderConversations = function() {
            var list = $("sidebarHistoryList");
            if (!list) { return; }
            
            if (A.sentinelConversations.length === 0) {
                list.innerHTML = '<div class="history-empty">暂无历史对话</div>';
                return;
            }
            
            var html = "";
            for (var i = A.sentinelConversations.length - 1; i >= 0; i--) {
                var conv = A.sentinelConversations[i];
                var isActive = conv.id === A.sentinelCurrentConvId;
                var title = conv.title || "新对话";
                if (title.length > 18) { title = title.substring(0, 18) + "..."; }
                
                var timeStr = "";
                try {
                    var d = new Date(conv.time);
                    var hours = d.getHours().toString().padStart(2, "0");
                    var mins = d.getMinutes().toString().padStart(2, "0");
                    timeStr = hours + ":" + mins;
                } catch(e) {}
                
                html += '<div class="chat-history-item' + (isActive ? ' active' : '') + '" data-conv-id="' + conv.id + '">';
                html += '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
                html += '<span style="flex:1;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + title + '</span>';
                html += '<span style="font-size:11px;color:var(--text-dim);opacity:0.8;">' + timeStr + '</span>';
                html += '</div>';
            }
            
            list.innerHTML = html;
            
            // 绑定点击事件
            var items = list.querySelectorAll(".chat-history-item");
            for (var j = 0; j < items.length; j++) {
                (function(item) {
                    item.addEventListener("click", function() {
                        var convId = item.getAttribute("data-conv-id");
                        A.sentinelLoadConversation(convId);
                    });
                })(items[j]);
            }
        };

        // localStorage存储键名
        var STORAGE_KEY = "sentinel_conversations_v1";
        
        // 保存到localStorage
        function saveToStorage() {
            try {
                var data = {
                    conversations: A.sentinelConversations,
                    currentConvId: A.sentinelCurrentConvId,
                    currentHistory: A.sentinelHistory
                };
                localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
            } catch(e) {
                console.warn("保存历史对话失败:", e);
            }
        }
        
        // 从localStorage加载
        function loadFromStorage() {
            try {
                var saved = localStorage.getItem(STORAGE_KEY);
                if (saved) {
                    var data = JSON.parse(saved);
                    if (data.conversations && Array.isArray(data.conversations)) {
                        A.sentinelConversations = data.conversations;
                    }
                    if (data.currentConvId && data.currentHistory) {
                        A.sentinelCurrentConvId = data.currentConvId;
                        A.sentinelHistory = data.currentHistory || [];
                    }
                }
            } catch(e) {
                console.warn("加载历史对话失败:", e);
            }
        }
        
        // 保存当前会话
        A.sentinelSaveCurrentConv = function() {
            if (A.sentinelHistory.length === 0) { return; }
            var firstUserMsg = "";
            for (var i = 0; i < A.sentinelHistory.length; i++) {
                if (A.sentinelHistory[i].role === "user") {
                    firstUserMsg = A.sentinelHistory[i].content;
                    break;
                }
            }
            
            var found = false;
            if (A.sentinelCurrentConvId) {
                for (var k = 0; k < A.sentinelConversations.length; k++) {
                    if (A.sentinelConversations[k].id === A.sentinelCurrentConvId) {
                        A.sentinelConversations[k].messages = A.sentinelHistory.slice();
                        A.sentinelConversations[k].title = firstUserMsg || A.sentinelConversations[k].title;
                        A.sentinelConversations[k].time = Date.now();
                        found = true;
                        break;
                    }
                }
            }
            
            if (!found) {
                if (!A.sentinelCurrentConvId) {
                    A.sentinelCurrentConvId = "conv_" + Date.now();
                }
                A.sentinelConversations.push({
                    id: A.sentinelCurrentConvId,
                    title: firstUserMsg || "新对话",
                    time: Date.now(),
                    messages: A.sentinelHistory.slice()
                });
            }
            saveToStorage();
            A.sentinelRenderConversations();
        };
        
        // 加载历史会话
        A.sentinelLoadConversation = function(convId) {
            if (convId === A.sentinelCurrentConvId) { return; }
            
            A.sentinelSaveCurrentConv();
            A.sentinelBusy = false;
            A.sentinelRemoveTyping();
            if ("speechSynthesis" in window) {
                try { window.speechSynthesis.cancel(); } catch(e) {}
            }
            
            for (var i = 0; i < A.sentinelConversations.length; i++) {
                if (A.sentinelConversations[i].id === convId) {
                    var conv = A.sentinelConversations[i];
                    A.sentinelCurrentConvId = convId;
                    A.sentinelHistory = conv.messages.slice();
                    
                    if (input) {
                        input.value = "";
                        input.disabled = false;
                        autoResizeTextarea();
                    }
                    if (sendBtn) { sendBtn.disabled = false; }
                    
                    var box = $("sentinelMessages");
                    if (box) {
                        box.innerHTML = "";
                        for (var j = 0; j < conv.messages.length; j++) {
                            var msg = conv.messages[j];
                            if (msg.role === "user") {
                                A.sentinelAddMsg("user", msg.content);
                            } else {
                                A.sentinelAddMsg("assistant", A.sentinelRenderMarkdown(msg.content), true);
                            }
                        }
                    }
                    A.sentinelRenderConversations();
                    A.sentinelSetStatus("ok", "在线 · 待命中");
                    saveToStorage();
                    return;
                }
            }
        };

        A.startMsgScroll = function() {
            var box = $("sentinelMessages");
            if (!box) { return; }
            if (A.msgScrollTimer) {
                clearInterval(A.msgScrollTimer);
                A.msgScrollTimer = null;
            }
        };

        A.stopMsgScroll = function() {
            if (A.msgScrollTimer) {
                clearInterval(A.msgScrollTimer);
                A.msgScrollTimer = null;
            }
        };

        A.sentinelAddTyping = function() {
            var box = $("sentinelMessages");
            if (!box) { return null; }
            var wrap = document.createElement("div");
            wrap.className = "sentinel-msg assistant";
            wrap.id = "sentinelTypingWrap";
            var avatar = document.createElement("div");
            avatar.className = "msg-avatar";
            avatar.innerHTML = '<svg viewBox="0 0 40 40" width="40" height="40"><polygon points="20,4 36,14 36,26 20,36 4,26 4,14" fill="none" stroke="#00f0ff" stroke-width="2"/><circle cx="20" cy="20" r="6" fill="none" stroke="#00f0ff" stroke-width="2"/><line x1="20" y1="14" x2="20" y2="26" stroke="#00f0ff" stroke-width="1.5"/><line x1="14" y1="20" x2="26" y2="20" stroke="#00f0ff" stroke-width="1.5"/></svg>';
            var bubble = document.createElement("div");
            bubble.className = "msg-bubble typing";
            bubble.innerHTML = "<span></span><span></span><span></span>";
            wrap.appendChild(avatar);
            wrap.appendChild(bubble);
            box.appendChild(wrap);
            box.scrollTop = box.scrollHeight;
        };

        A.sentinelRemoveTyping = function() {
            var tw = $("sentinelTypingWrap");
            if (tw) { tw.remove(); }
        };

        A.sentinelSpeak = function(text) {
            if (!A.sentinelVoiceOn || !("speechSynthesis" in window)) { return; }
            try {
                window.speechSynthesis.cancel();
                var u = new SpeechSynthesisUtterance(text);
                u.lang = "zh-CN";
                u.rate = 1;
                u.pitch = 1;
                window.speechSynthesis.speak(u);
            } catch (e) { /* 忽略语音异常 */ }
        };

        // ===== 语音广播（独立于AI回复语音开关） =====
        A.broadcastSpeak = function(text, onEnd) {
            if (!("speechSynthesis" in window)) { return false; }
            try {
                window.speechSynthesis.cancel();
                var u = new SpeechSynthesisUtterance(text);
                u.lang = "zh-CN";
                u.rate = 1.2;
                u.pitch = 1;
                if (onEnd) { u.onend = onEnd; }
                window.speechSynthesis.speak(u);
                return u;
            } catch (e) { return null; }
        };

        // 播报文案模板 - 精确描述各种违规类型
        A.BROADCAST_TEXT = {
            helmet: "现场发现作业人员没佩戴安全帽，请立即佩戴，保障施工安全",
            vest: "现场发现作业人员没穿反光衣，请立即穿戴，保障施工安全",
            fire: "现场发现明火，请立即排查火源，注意防火安全",
            smoke: "现场发现烟雾，请立即排查烟雾来源，注意防火安全",
            edge: "现场发现危险边缘，请立即做好防护措施",
            wire: "现场发现裸露电线，请立即断电处理，注意用电安全",
            water: "现场发现积水或油污，请立即清理，注意防滑安全",
            ladder: "现场发现高处作业，请确保系好安全带",
            scaffold: "现场发现脚手架，请检查脚手架安全状况"
        };

        // 手动播报（忽略去重，立即播放）
        A.manualBroadcast = function(type) {
            var text = A.BROADCAST_TEXT[type];
            if (!text) { return false; }
            var result = A.broadcastSpeak(text);
            var ok = result !== null && result !== false;
            A.sentinelAddMsg("assistant",
                '<p>🔊 <strong>语音广播已播报</strong></p>' +
                '<p style="color:#00f0ff;">「' + text + '」</p>' +
                (ok ? '' : '<p style="color:#f59e0b;">⚠ 浏览器不支持语音合成，文案已显示</p>'),
                true);
            return true;
        };

        // 合并违规类型为一句话
        A._getCombinedBroadcastText = function(types) {
            if (!types || types.length === 0) return "";
            if (types.length === 1) {
                return A.BROADCAST_TEXT[types[0]] || "";
            }
            // 多个违规合并成一句话
            var hasHelmet = types.indexOf("helmet") !== -1;
            var hasVest = types.indexOf("vest") !== -1;
            if (hasHelmet && hasVest && types.length === 2) {
                return "现场发现作业人员没佩戴安全帽、没穿反光衣，请立即佩戴安全帽、穿戴反光衣，保障施工安全";
            }
            // 其他组合直接拼接
            var texts = [];
            for (var i = 0; i < types.length; i++) {
                if (A.BROADCAST_TEXT[types[i]]) {
                    texts.push(A.BROADCAST_TEXT[types[i]]);
                }
            }
            return texts.join("；");
        };
        
        // 自动播报（带1分钟去重），由摄像头检测回调触发
        A.autoBroadcast = function(camId, violationTypes) {
            if (!A.autoBroadcastOn || !violationTypes || violationTypes.length === 0) { return; }
            console.log("[播报] autoBroadcast 调用，违规类型:", violationTypes);
            var now = Date.now();
            var newViolationTypes = [];
            for (var i = 0; i < violationTypes.length; i++) {
                var vtype = violationTypes[i];
                var key = (camId || "cam") + "_" + vtype;
                var last = A.broadcastCooldown[key] || 0;
                if (now - last < A.broadcastCooldownMs) {
                    // 在冷却期内，但违规仍存在，加入活跃列表用于循环
                    A.activeViolations[key] = vtype;
                    continue;
                }
                A.broadcastCooldown[key] = now;
                A.activeViolations[key] = vtype;
                newViolationTypes.push(vtype);
            }
            // 新违规合并成一句话播报
            if (newViolationTypes.length > 0) {
                var combined = A._getCombinedBroadcastText(newViolationTypes);
                if (combined) {
                    A.broadcastSpeak(combined);
                    A.sentinelAddMsg("assistant",
                        '<p>🚨 <strong>自动广播触发</strong>（摄像头' + (camId || "") + '）</p>' +
                        '<p style="color:#00f0ff;">「' + combined + '」</p>',
                        true);
                }
            }
            // 有活跃违规时启动/继续循环播报（连续播放）
            if (Object.keys(A.activeViolations).length > 0) {
                A.startBroadcastLoop(newViolationTypes.length > 0);
            }
        };

        // 启动循环播报（违规未整改持续播报-连续播放）
        A.startBroadcastLoop = function(interrupt) {
            if (interrupt && A.broadcastLoopRunning) {
                // 有新违规，打断当前播放，立即播放新的合并内容
                if ("speechSynthesis" in window) {
                    try { window.speechSynthesis.cancel(); } catch (e) {}
                }
                A._playNextBroadcast();
                return;
            }
            if (A.broadcastLoopRunning) { return; }
            A.broadcastLoopRunning = true;
            A._playNextBroadcast();
        };

        // 连续播放：播报结束后立即播放下一次
        A._playNextBroadcast = function() {
            if (!A.broadcastLoopRunning) { return; }
            var keys = Object.keys(A.activeViolations);
            if (keys.length === 0) {
                A.stopBroadcastLoop();
                return;
            }
            var types = [];
            for (var i = 0; i < keys.length; i++) {
                if (A.activeViolations[keys[i]]) { types.push(A.activeViolations[keys[i]]); }
            }
            if (types.length > 0) {
                var combined = A._getCombinedBroadcastText(types);
                if (combined) {
                    A.broadcastSpeak(combined, function() {
                        if (A.broadcastLoopRunning) {
                            A._playNextBroadcast();
                        }
                    });
                }
            }
        };

        // 停止循环播报
        A.stopBroadcastLoop = function() {
            A.broadcastLoopRunning = false;
            if (A.broadcastLoopTimer) {
                clearInterval(A.broadcastLoopTimer);
                A.broadcastLoopTimer = null;
            }
            if (A.noViolationCheckTimer) {
                clearInterval(A.noViolationCheckTimer);
                A.noViolationCheckTimer = null;
            }
            if ("speechSynthesis" in window) {
                try { window.speechSynthesis.cancel(); } catch (e) {}
            }
            A.activeViolations = {};
        };

        // 清除某摄像头的活跃违规（违规已整改时调用）
        A.clearActiveViolations = function(camId) {
            var prefix = (camId || "cam") + "_";
            var keys = Object.keys(A.activeViolations);
            for (var i = 0; i < keys.length; i++) {
                if (keys[i].indexOf(prefix) === 0) {
                    delete A.activeViolations[keys[i]];
                }
            }
            if (Object.keys(A.activeViolations).length === 0) {
                A.stopBroadcastLoop();
            }
        };

        // 识别广播指令，返回 true 表示已本地处理
        A.sentinelTryBroadcastCommand = function(text) {
            var t = (text || "").trim().toLowerCase().replace(/\s+/g, "");
            // 开启自动广播
            if (/(开启|打开|启动|启用).*(自动)?(广播|播报)/.test(t) || t === "开启广播" || t === "打开广播") {
                A.autoBroadcastOn = true;
                A.sentinelAddMsg("user", text.trim());
                A.sentinelAddMsg("assistant",
                    '<p>✅ <strong>自动语音广播已开启</strong></p>' +
                    '<p>摄像头监控检测到未戴安全帽、未穿反光衣等违规时，将自动TTS语音播报提醒。</p>' +
                    '<p style="color:#f59e0b;">⚠ 违规未整改期间将每15秒循环播报，直至违规消除。</p>' +
                    '<p style="color:#8b94a5;font-size:12px;">同一摄像头同一违规类型首次播报后1分钟内不重复触发新告警。</p>',
                    true);
                return true;
            }
            // 关闭自动广播
            if (/(关闭|停止|取消).*(自动)?(广播|播报)/.test(t) || t === "关闭广播" || t === "停止广播") {
                A.autoBroadcastOn = false;
                A.stopBroadcastLoop();
                if ("speechSynthesis" in window) { window.speechSynthesis.cancel(); }
                A.sentinelAddMsg("user", text.trim());
                A.sentinelAddMsg("assistant",
                    '<p>⏹ <strong>自动语音广播已关闭</strong></p>' +
                    '<p>摄像头检测到违规将不再自动播报，循环播报已停止。可随时说"开启自动广播"恢复。</p>',
                    true);
                return true;
            }
            // 手动播报安全帽提醒
            if (/(播报|广播|播放).*(安全帽|头盔)/.test(t) || /(安全帽|头盔).*(提醒|播报|广播)/.test(t)) {
                A.sentinelAddMsg("user", text.trim());
                A.manualBroadcast("helmet");
                return true;
            }
            // 手动播报反光衣提醒
            if (/(播报|广播|播放).*(反光衣|反光背心|背心)/.test(t) || /(反光衣|反光背心|背心).*(提醒|播报|广播)/.test(t)) {
                A.sentinelAddMsg("user", text.trim());
                A.manualBroadcast("vest");
                return true;
            }
            return false;
        };

        A.sentinelRenderMarkdown = function(text) {
            // 轻量 Markdown 渲染：代码块、加粗、换行、列表
            if (!text) { return ""; }
            var esc = String(text)
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;");
            // 代码块
            esc = esc.replace(/```([\s\S]*?)```/g, function(m, c) {
                return '<pre style="background:rgba(0,0,0,0.3);padding:8px 10px;border-radius:6px;overflow-x:auto;margin:6px 0;font-size:12px;color:#9fe;">' + c.replace(/^\n/, "") + '</pre>';
            });
            // 行内代码
            esc = esc.replace(/`([^`]+)`/g, '<code style="background:rgba(0,240,255,0.1);padding:1px 5px;border-radius:4px;font-size:12px;color:#00f0ff;">$1</code>');
            // 加粗
            esc = esc.replace(/\*\*([^*]+)\*\*/g, '<strong style="color:#00f0ff;">$1</strong>');
            // 列表项
            esc = esc.replace(/^\s*[-*]\s+(.+)$/gm, '<li>$1</li>');
            esc = esc.replace(/(<li>[\s\S]*?<\/li>)/g, function(m) { return '<ul style="margin:4px 0;padding-left:18px;">' + m + '</ul>'; });
            // 换行
            esc = esc.replace(/\n/g, "<br>");
            // 清理多余 ul 嵌套
            esc = esc.replace(/<\/ul><br><ul style="margin:4px 0;padding-left:18px;">/g, "");
            return esc;
        };

        A.sentinelSend = async function(text) {
            if (A.sentinelBusy || !text || !text.trim()) { return; }
            if (A.sentinelTryBroadcastCommand(text)) {
                if (input) {
                    input.value = "";
                    autoResizeTextarea();
                }
                return;
            }
            
            if (!A.sentinelCurrentConvId) {
                A.sentinelCurrentConvId = "conv_" + Date.now();
                A.sentinelRenderConversations();
            }
            
            var sendConvId = A.sentinelCurrentConvId;
            
            A.sentinelBusy = true;
            A.sentinelAddMsg("user", text.trim());
            A.sentinelHistory.push({ role: "user", content: text.trim() });
            if (input) {
                input.value = "";
                input.disabled = true;
                autoResizeTextarea();
            }
            if (sendBtn) { sendBtn.disabled = true; }
            A.sentinelSetStatus("thinking", "思考中 · 正在研判");
            A.sentinelAddTyping();

            // 携带最近一次检测结果作为上下文
            var ctx = null;
            if (A.lastDetection) {
                var d = A.lastDetection;
                ctx = {
                    total_detections: d.total_detections || 0,
                    alert_count: d.alert_count || 0,
                    elapsed: d.elapsed || 0,
                    detections: (d.detections || []).slice(0, 20)
                };
            }

            try {
                var resp = await fetch("/api/sentinel/chat/stream", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        message: text.trim(),
                        history: A.sentinelHistory.slice(-10, -1),
                        context: ctx
                    })
                });
                if (A.sentinelCurrentConvId !== sendConvId) { return; }
                if (!resp.ok) {
                    var errorData = await resp.json().catch(() => ({message: "请求失败"}));
                    if (A.sentinelCurrentConvId !== sendConvId) { return; }
                    A.sentinelRemoveTyping();
                    A.sentinelAddMsg("assistant", "⚠ " + (errorData.message || "研判失败"));
                    A.sentinelSetStatus("error", "异常 · " + (errorData.message || "请求失败"));
                    return;
                }
                var reader = resp.body.getReader();
                var decoder = new TextDecoder("utf-8");
                var fullReply = "";
                var bubble = null;
                var typingRemoved = false;

                while (true) {
                    if (A.sentinelCurrentConvId !== sendConvId) {
                        try { reader.cancel(); } catch(e) {}
                        return;
                    }
                    var { done, value } = await reader.read();
                    if (done) break;
                    var chunk = decoder.decode(value);
                    var lines = chunk.split("\n");
                    for (var i = 0; i < lines.length; i++) {
                        var line = lines[i].trim();
                        if (!line) continue;
                        if (A.sentinelCurrentConvId !== sendConvId) {
                            try { reader.cancel(); } catch(e) {}
                            return;
                        }
                        try {
                            var data = JSON.parse(line);
                            if (data.error) {
                                A.sentinelRemoveTyping();
                                A.sentinelAddMsg("assistant", "⚠ " + data.error);
                                A.sentinelSetStatus("error", "异常 · " + data.error);
                                return;
                            }
                            if (data.status === "success") {
                                A.sentinelRemoveTyping();
                                var reply = data.reply || "（无回复）";
                                A.sentinelAddMsg("assistant", A.sentinelRenderMarkdown(reply), true);
                                A.sentinelHistory.push({ role: "assistant", content: reply });
                                A.sentinelSpeak(reply);
                                A.sentinelSetStatus("ok", data.engine === "llm" ? "AI大模型 · 待命中" : "本地规则 · 待命中");
                                return;
                            }
                            var content = "";
                            if (data.choices && data.choices[0]) {
                                if (data.choices[0].delta && data.choices[0].delta.content) {
                                    content = data.choices[0].delta.content;
                                } else if (data.choices[0].message && data.choices[0].message.content) {
                                    content = data.choices[0].message.content;
                                }
                            }
                            if (content) {
                                if (!typingRemoved) {
                                    A.sentinelRemoveTyping();
                                    typingRemoved = true;
                                    bubble = A.sentinelAddMsg("assistant", "", true);
                                }
                                fullReply += content;
                                if (bubble) {
                                    bubble.innerHTML = A.sentinelRenderMarkdown(fullReply);
                                    var box = $("sentinelMessages");
                                    if (box) { box.scrollTop = box.scrollHeight; }
                                }
                            }
                        } catch (e) {
                        }
                    }
                }
                if (A.sentinelCurrentConvId !== sendConvId) { return; }
                if (fullReply) {
                    A.sentinelHistory.push({ role: "assistant", content: fullReply });
                    A.sentinelSpeak(fullReply);
                    A.sentinelSetStatus("ok", "AI大模型 · 待命中");
                } else {
                    A.sentinelRemoveTyping();
                    A.sentinelAddMsg("assistant", "⚠ 未收到回复");
                    A.sentinelSetStatus("error", "异常 · 未收到回复");
                }
            } catch (e) {
                if (A.sentinelCurrentConvId !== sendConvId) { return; }
                A.sentinelRemoveTyping();
                A.sentinelAddMsg("assistant", "⚠ 通信链路异常：" + (e && e.message ? e.message : "未知错误"));
                A.sentinelSetStatus("error", "通信异常");
            } finally {
                if (A.sentinelCurrentConvId === sendConvId) {
                    if (input) {
                        input.disabled = false;
                        input.focus();
                        autoResizeTextarea();
                    }
                    if (sendBtn) { sendBtn.disabled = false; }
                    A.sentinelBusy = false;
                }
                if (A.sentinelHistory.length > 40) {
                    A.sentinelHistory = A.sentinelHistory.slice(-40);
                }
                // 自动保存当前会话到历史列表
                A.sentinelSaveCurrentConv();
            }
        };

        form.addEventListener("submit", function(e) {
            e.preventDefault();
            var v = input.value;
            if (v && v.trim()) { A.sentinelSend(v); }
        });

        if (voiceBtn) {
            voiceBtn.addEventListener("click", function() {
                A.sentinelVoiceOn = !A.sentinelVoiceOn;
                voiceBtn.classList.toggle("active", A.sentinelVoiceOn);
                if (A.sentinelVoiceOn) {
                    A.msg("已开启语音广播");
                    voiceBtn.title = "语音广播已开启 - 点击关闭";
                } else {
                    A.msg("已关闭语音广播");
                    if ("speechSynthesis" in window) { window.speechSynthesis.cancel(); }
                    voiceBtn.title = "语音广播已关闭 - 点击开启";
                }
            });
        }

        // 新建对话：保存当前对话，开始新对话
        var newChatBtn = $("sentinelNewChatBtn");
        if (newChatBtn) {
            newChatBtn.addEventListener("click", function() {
                A.sentinelSaveCurrentConv();
                A.sentinelBusy = false;
                A.sentinelRemoveTyping();
                if ("speechSynthesis" in window) {
                    try { window.speechSynthesis.cancel(); } catch(e) {}
                }
                A.sentinelHistory = [];
                A.sentinelCurrentConvId = null;
                if (input) {
                    input.value = "";
                    input.disabled = false;
                    autoResizeTextarea();
                }
                if (sendBtn) { sendBtn.disabled = false; }
                if (msgBox) {
                    msgBox.innerHTML =
                        '<div class="sentinel-msg assistant">' +
                            '<div class="msg-avatar"><svg viewBox="0 0 40 40" width="40" height="40"><polygon points="20,4 36,14 36,26 20,36 4,26 4,14" fill="none" stroke="#00f0ff" stroke-width="2"/><circle cx="20" cy="20" r="6" fill="none" stroke="#00f0ff" stroke-width="2"/><line x1="20" y1="14" x2="20" y2="26" stroke="#00f0ff" stroke-width="1.5"/><line x1="14" y1="20" x2="26" y2="20" stroke="#00f0ff" stroke-width="1.5"/></svg></div>' +
                            '<div class="msg-bubble">' +
                                '<p>你好！我是AI哨兵，很高兴为您服务。👋</p>' +
                                '<p>我是您的全能智能助手，不仅可以帮您进行工地安全管控，还可以陪您聊天、解答各类问题。</p>' +
                                '<p><strong>我可以帮您：</strong></p>' +
                                '<ul>' +
                                    '<li>🔍 <strong>安全隐患排查</strong> — 基于检测结果识别违规与隐患</li>' +
                                    '<li>📢 <strong>语音广播</strong> — 生成现场播报稿</li>' +
                                    '<li>📋 <strong>违规处置</strong> — 出具整改通知单要点</li>' +
                                    '<li>💬 <strong>智能问答</strong> — 解答各类问题，支持日常聊天</li>' +
                                '</ul>' +
                                '<p>推荐指令：<strong>开启自动广播</strong>（检测到违规自动播报）、<strong>关闭自动广播</strong></p>' +
                            '</div>' +
                        '</div>';
                    msgBox.scrollTop = msgBox.scrollHeight;
                }
                A.sentinelRenderConversations();
                A.sentinelSetStatus("ok", "在线 · 待命中");
                renderRandomQuickActions();
                saveToStorage();
                A.msg("已新建对话");
            });
        }

        // 清除所有历史对话
        var clearHistoryBtn = $("sentinelClearHistoryBtn");
        if (clearHistoryBtn) {
            clearHistoryBtn.addEventListener("click", function() {
                if (A.sentinelConversations.length === 0 && A.sentinelHistory.length === 0) {
                    A.msg("历史对话已为空");
                    return;
                }
                A.sentinelBusy = false;
                A.sentinelRemoveTyping();
                if ("speechSynthesis" in window) {
                    try { window.speechSynthesis.cancel(); } catch(e) {}
                }
                A.sentinelConversations = [];
                A.sentinelHistory = [];
                A.sentinelCurrentConvId = null;
                if (input) {
                    input.value = "";
                    input.disabled = false;
                    autoResizeTextarea();
                }
                if (sendBtn) { sendBtn.disabled = false; }
                A.sentinelRenderConversations();
                renderRandomQuickActions();
                localStorage.removeItem(STORAGE_KEY);
                if (msgBox) {
                    msgBox.innerHTML =
                        '<div class="sentinel-msg assistant">' +
                            '<div class="msg-avatar"><svg viewBox="0 0 40 40" width="40" height="40"><polygon points="20,4 36,14 36,26 20,36 4,26 4,14" fill="none" stroke="#00f0ff" stroke-width="2"/><circle cx="20" cy="20" r="6" fill="none" stroke="#00f0ff" stroke-width="2"/><line x1="20" y1="14" x2="20" y2="26" stroke="#00f0ff" stroke-width="1.5"/><line x1="14" y1="20" x2="26" y2="20" stroke="#00f0ff" stroke-width="1.5"/></svg></div>' +
                            '<div class="msg-bubble">' +
                                '<p>🧹 <strong>历史对话已清除</strong></p>' +
                                '<p style="color:#8b94a5;font-size:12px;">所有历史对话已清空，您可以开始新的对话。</p>' +
                            '</div>' +
                        '</div>';
                    msgBox.scrollTop = msgBox.scrollHeight;
                }
                A.msg("已清除所有历史对话");
            });
        }

        // 初始化渲染历史列表
        loadFromStorage();
        if (msgBox && A.sentinelHistory.length > 0) {
            msgBox.innerHTML = "";
            for (var m = 0; m < A.sentinelHistory.length; m++) {
                var savedMsg = A.sentinelHistory[m];
                if (savedMsg.role === "user") {
                    A.sentinelAddMsg("user", savedMsg.content);
                } else {
                    A.sentinelAddMsg("assistant", A.sentinelRenderMarkdown(savedMsg.content), true);
                }
            }
        }
        A.sentinelRenderConversations();
        if (msgBox) { msgBox.scrollTop = msgBox.scrollHeight; }
    };

    A.init = function() {
        // 全局监听fetch，遇到401未登录自动跳转到登录页
        var originalFetch = window.fetch;
        window.fetch = async function() {
            var resp = await originalFetch.apply(this, arguments);
            if (resp.status === 401) {
                // 未登录，跳转到登录页
                window.location.replace("/login");
            }
            return resp;
        };
        
        var links = document.querySelectorAll(".nav-link, .nav-dropdown-item");
        for (var i = 0; i < links.length; i++) {
            (function(link) {
                link.addEventListener("click", function(e) {
                    e.preventDefault();
                    var tab = link.getAttribute("data-tab");
                    var allLinks = document.querySelectorAll(".nav-link, .nav-dropdown-item");
                    for (var j = 0; j < allLinks.length; j++) {
                        allLinks[j].classList.remove("active");
                    }
                    link.classList.add("active");
                    var allPanels = document.querySelectorAll(".panel");
                    for (var j = 0; j < allPanels.length; j++) {
                        allPanels[j].classList.remove("active");
                    }
                    var panel = $(tab + "-panel");
                    if (panel) {
                        panel.classList.add("active");
                    }
                    if (tab === "camera") { A.loadCams(); }
                    else if (tab === "dashboard") { A.loadDash(); }
                    else if (tab === "violations") { A.loadVio(); }
                    else if (tab === "reports") { A.loadReports(); }
                    else if (tab === "history") { A.loadHistory(); }
                    else if (tab === "samples") { A.loadSamples(); }
                });
            })(links[i]);
        }

        
        A.initUpload();
        A.initVideo();
        A.initCam();
        A.initParticles();
        A.initSamples();
        A.initUserCenter();
        A.initAdminCenter();
        A.initLogout();
        A.initSentinel();
        
        A.loadCams();
        A.loadDash();
        A.loadVio();
        A.loadReports();
        A.loadSamples();
        
        document.addEventListener("click", function(e) {
            var btn = e.target.closest(".resolve-btn");
            if (btn) {
                var id = btn.getAttribute("data-id");
                if (id) {
                    A.resolveViolation(parseInt(id));
                }
                return;
            }
            
            var reportBtn = e.target.closest(".report-export");
            if (reportBtn) {
                A.exportReport(reportBtn.getAttribute("data-report-url"));
                return;
            }

            var noticeBtn = e.target.closest(".notice-export");
            if (noticeBtn) {
                A.exportReport("/api/reports/rectification-notice/" + noticeBtn.getAttribute("data-id") + "?format=" + noticeBtn.getAttribute("data-format"));
                return;
            }

            var batchBtn = e.target.closest(".batch-export");
            if (batchBtn) {
                A.batchExportNotices(batchBtn.getAttribute("data-format") || "pdf");
                return;
            }

            var selectBtn = e.target.closest("#selectAllViolations");
            if (selectBtn) {
                A.toggleSelectViolations();
                return;
            }

            var cameraExportBtn = e.target.closest("#cameraExportReport");
            if (cameraExportBtn) {
                A.exportReport("/api/reports/realtime-analysis?format=pdf");
                return;
            }

            var configuredReportBtn = e.target.closest("#exportConfiguredReport");
            if (configuredReportBtn) {
                var fmtEl = $("reportFormat");
                var fmt = fmtEl ? fmtEl.value : "pdf";
                A.exportReport("/api/reports/safety-check?format=" + encodeURIComponent(fmt));
                return;
            }

            var refreshReportsBtn = e.target.closest("#refreshReports");
            if (refreshReportsBtn) {
                A.loadReports();
                return;
            }
            
            var clearBtn = e.target.closest("#clearViolations");
            if (clearBtn) {
                A.clearViolations();
            }
        });
        
        var clearHistoryBtn = $("clearHistory");
        if (clearHistoryBtn) {
            clearHistoryBtn.onclick = function() {
                A.showPasswordModal(async function(password) {
                    try {
                        var resp = await fetch("/api/history", {
                            method: "DELETE",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ password: password })
                        });
                        var data = await resp.json();
                        if (data.status === "success") {
                            A.msg(data.message || "记录已清空");
                            A.loadHistory();
                        } else {
                            A.msg(data.message || "操作失败");
                        }
                    } catch (e) {
                        A.msg("操作失败");
                    }
                });
            };
        }
        
        var refreshDashboardBtn = $("refreshDashboard");
        if (refreshDashboardBtn) {
            refreshDashboardBtn.onclick = function() { A.loadDash(); };
        }
    };
    
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function() { A.init(); });
    } else {
        A.init();
    }
})();