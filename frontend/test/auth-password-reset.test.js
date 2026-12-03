import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const read = (path) => readFile(new URL(`../${path}`, import.meta.url), "utf8");

test("password reset sends the password and reset token in the correct positions", async () => {
  const page = await read("src/pages/public/ForgotPasswordPage.jsx");
  const service = await read("src/services/auth.service.js");

  assert.match(
    page,
    /authService\.resetPassword\(resetEmail,\s*password,\s*resetToken\)/,
  );
  assert.doesNotMatch(
    page,
    /authService\.resetPassword\(resetEmail,\s*resetToken,\s*password\)/,
  );
  assert.match(
    service,
    /resetPassword:\s*\(email,\s*newPassword,\s*resetToken\)/,
  );
  assert.match(service, /new_password:\s*newPassword/);
  assert.match(service, /reset_token:\s*resetToken/);
});

test("login and both registration forms link to dedicated account recovery", async () => {
  const [routes, login, school, account, recovery] = await Promise.all([
    read("src/routes/publicRoutes.jsx"),
    read("src/pages/public/LoginPage.jsx"),
    read("src/pages/public/RegisterPage.jsx"),
    read("src/features/auth/AccountRegistrationForm.jsx"),
    read("src/pages/public/ForgotPasswordPage.jsx"),
  ]);

  assert.match(routes, /path="\/recover-account" element={<ForgotPasswordPage/);
  assert.match(login, /to="\/recover-account"/);
  assert.match(school, /redirectTo === "\/recover-account"/);
  assert.match(account, /result\?\.redirect_to === "\/recover-account"/);
  assert.match(recovery, /useState\(state\?\.emailPrefill/);
  assert.match(recovery, /If your account can be recovered/);
});
