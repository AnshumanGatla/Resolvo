// Toggle a password input and switch the Bootstrap eye icon.
function togglePassword(button) {
    const input = document.getElementById(button.dataset.passwordToggle);
    if (!input) return;
    const showPassword = input.type === 'password';
    input.type = showPassword ? 'text' : 'password';
    button.setAttribute('aria-label', showPassword ? 'Hide password' : 'Show password');
    button.setAttribute('aria-pressed', String(showPassword));
    const icon = button.querySelector('i');
    if (icon) {
        icon.classList.toggle('bi-eye', !showPassword);
        icon.classList.toggle('bi-eye-slash', showPassword);
    }
}

// Connect every password toggle button to the reusable function.
document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
    button.addEventListener('click', function () {
        togglePassword(button);
    });
});

// Validate requester email in addition to HTML email behavior.
const submitForm = document.getElementById('submit-ticket-form');
const emailInput = document.getElementById('email');
const emailError = document.getElementById('email-error');

function isValidRequesterEmail(value) {
    const email = value.trim();
    const pattern = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
    return pattern.test(email);
}

if (submitForm && emailInput && emailError) {
    function checkRequesterEmail() {
        emailInput.value = emailInput.value.trim();
        const valid = isValidRequesterEmail(emailInput.value);
        emailError.textContent = valid ? '' : 'Enter a valid email address, such as ram@gmail.com.';
        emailInput.setAttribute('aria-invalid', String(!valid));
        return valid;
    }

    emailInput.addEventListener('blur', checkRequesterEmail);
    submitForm.addEventListener('submit', function (event) {
        if (!checkRequesterEmail()) event.preventDefault();
    });
}

// Clear staff login fields whenever the login page opens.
window.addEventListener('DOMContentLoaded', function () {
    const loginForm = document.getElementById('staff-login-form');
    if (loginForm) {
        loginForm.reset();
    }
});

// Remove temporary login and status messages after a few seconds.
window.addEventListener('DOMContentLoaded', function () {
    const temporaryMessages = document.querySelectorAll('.login-message, main.page-content > .alert');
    temporaryMessages.forEach(function (message) {
        window.setTimeout(function () {
            message.style.transition = 'opacity 180ms ease';
            message.style.opacity = '0';
            window.setTimeout(function () {
                if (message.parentNode) message.parentNode.removeChild(message);
            }, 200);
        }, 8000);
    });
});

// Validate that tracking includes both required values.
const trackForm = document.getElementById('track-form');
if (trackForm) {
    trackForm.addEventListener('submit', function (event) {
        const reference = document.getElementById('reference');
        const requesterEmail = document.getElementById('requester_email');
        if (!reference || !reference.value.trim() || !requesterEmail || !requesterEmail.value.trim()) {
            event.preventDefault();
            alert('Enter both the ticket reference and requester email.');
        }
    });
}

// Keep the shared mobile hamburger menu open and close it after link selection.
const mainNav = document.getElementById('mainNav');
const hamburgerButton = document.querySelector('.navbar-toggler');

if (mainNav && hamburgerButton) {
    mainNav.addEventListener('shown.bs.collapse', function () {
        hamburgerButton.setAttribute('aria-expanded', 'true');
        hamburgerButton.setAttribute('aria-label', 'Close navigation menu');
    });
    mainNav.addEventListener('hidden.bs.collapse', function () {
        hamburgerButton.setAttribute('aria-expanded', 'false');
        hamburgerButton.setAttribute('aria-label', 'Open navigation menu');
    });
    mainNav.querySelectorAll('a.nav-link').forEach(function (link) {
        link.addEventListener('click', function () {
            if (window.innerWidth < 992 && window.bootstrap && window.bootstrap.Collapse) {
                window.bootstrap.Collapse.getOrCreateInstance(mainNav).hide();
            }
        });
    });
}
