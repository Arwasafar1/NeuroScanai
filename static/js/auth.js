// Show/hide password + strength meter on sign up
document.querySelectorAll('.pw-toggle').forEach(btn => {
  btn.addEventListener('click', () => {
    const input = document.getElementById(btn.dataset.target);
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.textContent = show ? 'Hide' : 'Show';
    btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
  });
});

const signup = document.getElementById('signupForm');
if (signup) {
  const pw = document.getElementById('password');
  const pw2 = document.getElementById('password2');
  const bar = document.getElementById('pwBar');
  const hint = document.getElementById('pwHint');

  const strength = v => {
    let s = 0;
    if (v.length >= 8) s++;
    if (v.length >= 12) s++;
    if (/[a-z]/.test(v) && /[A-Z]/.test(v)) s++;
    if (/\d/.test(v)) s++;
    if (/[^A-Za-z0-9]/.test(v)) s++;
    return s;
  };
  pw.addEventListener('input', () => {
    const s = strength(pw.value);
    const levels = [['', 0], ['weak', 25], ['weak', 25], ['fair', 55], ['good', 80], ['strong', 100]];
    const [cls, w] = levels[s];
    bar.className = cls;
    bar.style.width = (pw.value ? w : 0) + '%';
    hint.textContent = !pw.value ? 'At least 8 characters, with letters and numbers.'
      : `Strength: ${cls || 'weak'}`;
  });

  signup.addEventListener('submit', e => {
    const v = pw.value;
    let msg = '';
    if (signup.full_name.value.trim().length < 3) msg = 'Please enter your full name.';
    else if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(signup.email.value.trim())) msg = 'Please enter a valid email address.';
    else if (v.length < 8 || !/[A-Za-z]/.test(v) || !/\d/.test(v)) msg = 'Password must be at least 8 characters and include letters and numbers.';
    else if (v !== pw2.value) msg = 'Passwords do not match.';
    else if (!signup.agree.checked) msg = 'Please confirm you are a licensed healthcare professional.';
    if (msg) { e.preventDefault(); toast(msg, 'error'); }
  });
}
