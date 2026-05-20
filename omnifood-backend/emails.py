import os
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail, To

SENDGRID_API_KEY = os.getenv("SENDGRID_API_KEY", "")
EMAIL_FROM       = os.getenv("EMAIL_FROM", "noreply@omnifood.com")
EMAIL_FROM_NAME  = os.getenv("EMAIL_FROM_NAME", "Omnifood")
APP_URL          = os.getenv("APP_URL", "http://localhost:5500")


def _send(to_email, subject, html):
    """Base send function. Returns True on success, False on failure."""
    if not SENDGRID_API_KEY:
        print(f"[EMAIL SKIPPED — no API key] To: {to_email} | Subject: {subject}")
        return False

    try:
        message = Mail(
            from_email=(EMAIL_FROM, EMAIL_FROM_NAME),
            to_emails=To(to_email),
            subject=subject,
            html_content=html
        )
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        sg.send(message)
        print(f"[EMAIL SENT] To: {to_email} | Subject: {subject}")
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False


def _base_template(content, preview=""):
    """Wraps content in a clean branded email shell."""
    return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Omnifood</title>
</head>
<body style="margin:0;padding:0;background:#f4f4f0;font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;">

  <!-- Preview text -->
  <span style="display:none;max-height:0;overflow:hidden;">{preview}</span>

  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f0;padding:40px 0;">
    <tr>
      <td align="center">
        <table width="600" cellpadding="0" cellspacing="0"
               style="max-width:600px;width:100%;background:#ffffff;
                      border-radius:20px;overflow:hidden;
                      box-shadow:0 4px 24px rgba(0,0,0,0.07);">

          <!-- Header -->
          <tr>
            <td style="background:linear-gradient(135deg,#ff7b00,#ff9838);
                       padding:36px 40px;text-align:center;">
              <h1 style="margin:0;color:#fff;font-size:28px;
                         font-weight:800;letter-spacing:-0.5px;">
                🍽 Omnifood
              </h1>
              <p style="margin:8px 0 0;color:rgba(255,255,255,0.85);font-size:14px;">
                AI-powered nutrition, personalised for you
              </p>
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:40px;">
              {content}
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="background:#f8f8f6;padding:28px 40px;
                       text-align:center;border-top:1px solid #eee;">
              <p style="margin:0;font-size:12px;color:#999;line-height:1.6;">
                © 2025 Omnifood · 623 Harrison St, San Francisco, CA<br/>
                <a href="{APP_URL}" style="color:#ff7b00;text-decoration:none;">
                  Visit dashboard
                </a>
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""


def _btn(text, url):
    return f"""
<div style="text-align:center;margin:32px 0;">
  <a href="{url}"
     style="display:inline-block;padding:16px 36px;
            background:linear-gradient(135deg,#ff7b00,#ff9838);
            color:#fff;font-size:16px;font-weight:700;
            border-radius:14px;text-decoration:none;
            box-shadow:0 8px 20px rgba(255,123,0,0.3);">
    {text}
  </a>
</div>"""


def _meal_row(day, name, calories, protein, carbs, fat):
    return f"""
<tr>
  <td style="padding:12px 16px;font-weight:700;color:#ff7b00;
             font-size:14px;width:100px;">{day}</td>
  <td style="padding:12px 16px;font-size:14px;color:#333;">{name}</td>
  <td style="padding:12px 16px;font-size:13px;color:#888;
             text-align:right;">{calories} kcal</td>
  <td style="padding:12px 16px;font-size:13px;color:#3b82f6;
             text-align:right;">{protein}g P</td>
</tr>"""


# ═══════════════════════════════════════════════════════════════════
# PUBLIC FUNCTIONS
# ═══════════════════════════════════════════════════════════════════

def send_welcome(name, email):
    content = f"""
<h2 style="margin:0 0 8px;font-size:24px;font-weight:800;color:#1a1a1a;">
  Welcome to Omnifood, {name}! 🎉
</h2>
<p style="margin:0 0 24px;font-size:15px;color:#555;line-height:1.7;">
  Your account is set up and ready to go. Head to your dashboard to generate
  your first personalised AI meal plan — it takes about 10 seconds.
</p>

<div style="background:#fdf2e9;border-radius:14px;padding:24px;margin-bottom:28px;">
  <p style="margin:0 0 12px;font-size:14px;font-weight:700;color:#ff7b00;">
    🚀 What you can do right now:
  </p>
  <ul style="margin:0;padding-left:20px;font-size:14px;color:#555;line-height:2;">
    <li>Generate a personalised 7-day meal plan</li>
    <li>Get your weekly shopping list automatically</li>
    <li>Track your nutrition — calories, protein, carbs, fat</li>
    <li>Swap any meal with one click</li>
  </ul>
</div>

{_btn("Go to My Dashboard", APP_URL + "/dashboard.html")}

<p style="margin:24px 0 0;font-size:13px;color:#aaa;text-align:center;">
  Need help? Reply to this email and we'll get back to you.
</p>
"""
    _send(
        email,
        "Welcome to Omnifood — your plan is ready 🍽",
        _base_template(content, preview=f"Hi {name}, your Omnifood account is ready.")
    )


def send_payment_receipt(name, email, plan, amount, reference):
    content = f"""
<h2 style="margin:0 0 8px;font-size:24px;font-weight:800;color:#1a1a1a;">
  Payment confirmed ✅
</h2>
<p style="margin:0 0 28px;font-size:15px;color:#555;line-height:1.7;">
  Thanks for subscribing, {name}! Your <strong>{plan} plan</strong> is now active.
</p>

<table width="100%" cellpadding="0" cellspacing="0"
       style="background:#f8f8f6;border-radius:14px;overflow:hidden;
              margin-bottom:28px;">
  <tr>
    <td style="padding:20px 24px;font-size:14px;
               border-bottom:1px solid #eee;color:#555;">Plan</td>
    <td style="padding:20px 24px;font-size:14px;font-weight:700;
               border-bottom:1px solid #eee;text-align:right;">{plan}</td>
  </tr>
  <tr>
    <td style="padding:20px 24px;font-size:14px;
               border-bottom:1px solid #eee;color:#555;">Amount paid</td>
    <td style="padding:20px 24px;font-size:14px;font-weight:700;
               border-bottom:1px solid #eee;text-align:right;
               color:#ff7b00;">GHc {amount:.2f}</td>
  </tr>
  <tr>
    <td style="padding:20px 24px;font-size:14px;color:#555;">Reference</td>
    <td style="padding:20px 24px;font-size:13px;font-family:monospace;
               text-align:right;color:#888;">{reference}</td>
  </tr>
</table>

<div style="background:#ecfdf5;border-radius:14px;padding:20px 24px;
            margin-bottom:28px;border-left:4px solid #10b981;">
  <p style="margin:0;font-size:14px;color:#065f46;font-weight:600;">
    🎉 You now have unlimited meal plan generation and access to
    all premium features.
  </p>
</div>

{_btn("Go to Dashboard", APP_URL + "/dashboard.html")}
"""
    _send(
        email,
        f"Payment confirmed — {plan} plan activated 🎉",
        _base_template(content, preview=f"Your {plan} plan is now active.")
    )


def send_weekly_plan(name, email, meals):
    """
    meals: list of dicts with keys day, name, calories, protein, carbs, fat
    """
    DAYS = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]

    total_cal  = sum(m.get("calories", 0) for m in meals)
    total_pro  = sum(m.get("protein",  0) for m in meals)
    total_carb = sum(m.get("carbs",    0) for m in meals)
    total_fat  = sum(m.get("fat",      0) for m in meals)

    rows = "".join([
        _meal_row(
            DAYS[i] if i < 7 else f"Day {i+1}",
            m.get("name", ""),
            m.get("calories", 0),
            m.get("protein",  0),
            m.get("carbs",    0),
            m.get("fat",      0)
        )
        for i, m in enumerate(meals)
    ])

    content = f"""
<h2 style="margin:0 0 8px;font-size:24px;font-weight:800;color:#1a1a1a;">
  Your meal plan for this week 🗓
</h2>
<p style="margin:0 0 28px;font-size:15px;color:#555;line-height:1.7;">
  Hi {name}, here's your personalised plan. Tap any meal to see the
  full recipe and shopping list.
</p>

<!-- Macro summary -->
<table width="100%" cellpadding="0" cellspacing="0"
       style="background:#fdf2e9;border-radius:14px;
              overflow:hidden;margin-bottom:28px;">
  <tr>
    <td style="padding:16px;text-align:center;">
      <p style="margin:0;font-size:22px;font-weight:800;color:#ff7b00;">
        {total_cal:,}
      </p>
      <p style="margin:4px 0 0;font-size:12px;color:#888;">Total kcal</p>
    </td>
    <td style="padding:16px;text-align:center;border-left:1px solid #f0e0cc;">
      <p style="margin:0;font-size:22px;font-weight:800;color:#3b82f6;">{total_pro}g</p>
      <p style="margin:4px 0 0;font-size:12px;color:#888;">Protein</p>
    </td>
    <td style="padding:16px;text-align:center;border-left:1px solid #f0e0cc;">
      <p style="margin:0;font-size:22px;font-weight:800;color:#f59e0b;">{total_carb}g</p>
      <p style="margin:4px 0 0;font-size:12px;color:#888;">Carbs</p>
    </td>
    <td style="padding:16px;text-align:center;border-left:1px solid #f0e0cc;">
      <p style="margin:0;font-size:22px;font-weight:800;color:#10b981;">{total_fat}g</p>
      <p style="margin:4px 0 0;font-size:12px;color:#888;">Fat</p>
    </td>
  </tr>
</table>

<!-- Meal table -->
<table width="100%" cellpadding="0" cellspacing="0"
       style="border-radius:14px;overflow:hidden;
              border:1px solid #eee;margin-bottom:28px;">
  <thead>
    <tr style="background:#f8f8f6;">
      <th style="padding:12px 16px;font-size:12px;font-weight:700;
                 color:#aaa;text-align:left;text-transform:uppercase;">Day</th>
      <th style="padding:12px 16px;font-size:12px;font-weight:700;
                 color:#aaa;text-align:left;text-transform:uppercase;">Meal</th>
      <th style="padding:12px 16px;font-size:12px;font-weight:700;
                 color:#aaa;text-align:right;text-transform:uppercase;">Cal</th>
      <th style="padding:12px 16px;font-size:12px;font-weight:700;
                 color:#aaa;text-align:right;text-transform:uppercase;">Protein</th>
    </tr>
  </thead>
  <tbody>
    {rows}
  </tbody>
</table>

{_btn("View Full Plan + Shopping List", APP_URL + "/meal-plan.html")}

<p style="margin:24px 0 0;font-size:13px;color:#aaa;text-align:center;">
  Want a different plan? <a href="{APP_URL}/dashboard.html"
  style="color:#ff7b00;text-decoration:none;">Regenerate on the dashboard</a>.
</p>
"""
    _send(
        email,
        "Your Omnifood meal plan for this week 🍽",
        _base_template(content, preview=f"Hi {name}, your weekly plan is ready — {total_cal:,} kcal this week.")
    )

def send_password_reset(name, email, reset_url):
    content = f"""
<h2 style="margin:0 0 8px;font-size:24px;font-weight:800;color:#1a1a1a;">
  Reset your password
</h2>
<p style="margin:0 0 28px;font-size:15px;color:#555;line-height:1.7;">
  Hi {name}, we received a request to reset your Omnifood password.
  Click the button below to choose a new one.
</p>

<div style="background:#fdf2e9;border-radius:14px;padding:20px 24px;
            margin-bottom:28px;border-left:4px solid #ff7b00;">
  <p style="margin:0;font-size:14px;color:#c05a00;font-weight:600;">
    ⏱ This link expires in <strong>1 hour</strong> and can only be used once.
  </p>
</div>

{_btn("Reset my password", reset_url)}

<p style="margin:28px 0 0;font-size:13px;color:#aaa;text-align:center;">
  If you didn't request this, you can safely ignore this email.
  Your password won't change.
</p>
"""
    _send(
        email,
        "Reset your Omnifood password",
        _base_template(content, preview="Reset your Omnifood password — link expires in 1 hour.")
    )