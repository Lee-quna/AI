(function() {
    "use strict";

    // ===== DOM 引用 =====
    var loginForm = document.getElementById('loginForm');
    var usernameInput = document.getElementById('username');
    var passwordInput = document.getElementById('password');
    var loginBtn = document.getElementById('loginBtn');
    var btnText = loginBtn.querySelector('.btn-text');
    var btnLoader = loginBtn.querySelector('.btn-loader');
    var loginError = document.getElementById('loginError');
    var errorMessage = document.getElementById('loginErrorMessage');
    var rememberMe = document.getElementById('rememberMe');
    var passwordToggle = document.getElementById('passwordToggle');
    var eyeIcon = document.getElementById('eyeIcon');
    var forgotPwdLink = document.getElementById('forgotPwdLink');
    var forgotPwdModal = document.getElementById('forgotPwdModal');
    var forgotPwdClose = document.getElementById('forgotPwdClose');
    var forgotPwdOkBtn = document.getElementById('forgotPwdOkBtn');

    // ===== 粒子背景 =====
    function initParticles() {
        var canvas = document.getElementById('particleCanvas');
        if (!canvas) return;
        var ctx = canvas.getContext('2d');
        var particles = [];
        var mouseX = 0, mouseY = 0;

        function resize() {
            canvas.width = window.innerWidth;
            canvas.height = window.innerHeight;
        }
        resize();
        window.addEventListener('resize', resize);

        for (var i = 0; i < 80; i++) {
            particles.push({
                x: Math.random() * canvas.width,
                y: Math.random() * canvas.height,
                vx: (Math.random() - 0.5) * 0.5,
                vy: (Math.random() - 0.5) * 0.5,
                size: Math.random() * 2 + 0.5,
                alpha: Math.random() * 0.5 + 0.2
            });
        }

        canvas.addEventListener('mousemove', function(e) {
            mouseX = e.clientX;
            mouseY = e.clientY;
        });

        function animate() {
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            for (var i = 0; i < particles.length; i++) {
                var p = particles[i];
                p.x += p.vx;
                p.y += p.vy;
                if (p.x < 0) p.x = canvas.width;
                if (p.x > canvas.width) p.x = 0;
                if (p.y < 0) p.y = canvas.height;
                if (p.y > canvas.height) p.y = 0;

                var dx = mouseX - p.x;
                var dy = mouseY - p.y;
                var dist = Math.sqrt(dx * dx + dy * dy);
                if (dist < 150) {
                    p.vx -= dx * 0.0001;
                    p.vy -= dy * 0.0001;
                }

                ctx.beginPath();
                ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
                ctx.fillStyle = 'rgba(0, 240, 255, ' + p.alpha + ')';
                ctx.fill();
            }
            requestAnimationFrame(animate);
        }
        animate();
    }

    // ===== 密码可见切换 =====
    function togglePasswordVisibility() {
        var isPassword = passwordInput.type === 'password';
        passwordInput.type = isPassword ? 'text' : 'password';
        if (isPassword) {
            eyeIcon.innerHTML = '<path d=\"M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/><line x1=\"1\" y1=\"1\" x2=\"23\" y2=\"23\" stroke=\"currentColor\" stroke-width=\"2\"/>';
        } else {
            eyeIcon.innerHTML = '<path d=\"M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/><circle cx=\"12\" cy=\"12\" r=\"3\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/>';
        }
    }

    // ===== 显示错误 =====
    function showError(msg) {
        errorMessage.textContent = msg;
        loginError.style.display = 'flex';
    }

    function hideError() {
        loginError.style.display = 'none';
    }

    // ===== 设置加载状态 =====
    function setLoading(loading) {
        if (loading) {
            loginBtn.disabled = true;
            btnText.style.opacity = '0.3';
            btnLoader.style.display = 'block';
        } else {
            loginBtn.disabled = false;
            btnText.style.opacity = '1';
            btnLoader.style.display = 'none';
        }
    }

    // ===== 登录请求 =====
    async function handleLogin(e) {
        e.preventDefault();
        hideError();

        var username = usernameInput.value.trim();
        var password = passwordInput.value;

        if (!username) {
            showError('请输入用户名');
            usernameInput.focus();
            return;
        }
        if (!password) {
            showError('请输入密码');
            passwordInput.focus();
            return;
        }

        setLoading(true);

        try {
            var resp = await fetch('/api/auth/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: username,
                    password: password,
                    remember: rememberMe.checked
                })
            });

            var data = await resp.json();

            if (data.status === 'success') {
                // 登录成功，跳转到主页面
                window.location.href = '/';
            } else {
                showError(data.message || '登录失败，请检查用户名和密码');
                passwordInput.value = '';
                passwordInput.focus();
            }
        } catch (err) {
            showError('网络错误，请检查服务器连接');
            console.error('Login error:', err);
        } finally {
            setLoading(false);
        }
    }

    // ===== 忘记密码弹窗 =====
    function showForgotPwdModal() {
        forgotPwdModal.style.display = 'flex';
    }

    function closeForgotPwdModal() {
        forgotPwdModal.style.display = 'none';
    }

    // ===== 自动检测已登录 =====
    async function checkLoggedIn() {
        try {
            var resp = await fetch('/api/auth/check');
            if (resp.ok) {
                var data = await resp.json();
                if (data.authenticated) {
                    window.location.href = '/';
                }
            }
        } catch (e) {
            // 服务器未启动或未登录，留在登录页
        }
    }

    // ===== 绑定事件 =====
    function init() {
        initParticles();

        loginForm.addEventListener('submit', handleLogin);
        passwordToggle.addEventListener('click', togglePasswordVisibility);

        // Enter键触发登录
        passwordInput.addEventListener('keydown', function(e) {
            if (e.key === 'Enter') loginForm.dispatchEvent(new Event('submit'));
        });

        // 忘记密码
        forgotPwdLink.addEventListener('click', function(e) {
            e.preventDefault();
            showForgotPwdModal();
        });
        forgotPwdClose.addEventListener('click', closeForgotPwdModal);
        forgotPwdOkBtn.addEventListener('click', closeForgotPwdModal);
        forgotPwdModal.addEventListener('click', function(e) {
            if (e.target === forgotPwdModal) closeForgotPwdModal();
        });

        // 输入时隐藏错误
        usernameInput.addEventListener('input', hideError);
        passwordInput.addEventListener('input', hideError);

        // 检查是否已登录
        checkLoggedIn();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
