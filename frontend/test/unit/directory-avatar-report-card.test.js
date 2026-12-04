import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const read = (path) => readFile(new URL(path, import.meta.url), "utf8");

test("people directory renders real photos with a neutral icon fallback", async () => {
  const source = await read("../../src/components/people/PeopleDirectory.jsx");

  assert.match(source, /avatarSrc && !imageFailed/);
  assert.match(source, /object-cover object-center/);
  assert.match(source, /onError=\{\(\) => \{\s*setImageFailed\(true\);\s*onAvatarError\?\.\(\);/);
  assert.match(source, /h-\[1\.125rem\] w-\[1\.125rem\]/);
  assert.doesNotMatch(source, /fallbackInitials|const initials/);
});

test("student, teacher and parent directory identities use shared avatar URL resolution", async () => {
  const [students, memberships] = await Promise.all([
    read("../../src/pages/admin/StudentDirectoryPage.jsx"),
    read("../../src/pages/admin/MembershipDirectoryPage.jsx"),
  ]);

  assert.equal(
    (students.match(/avatarSrc=\{getAvatarSrcFromRecord\(student\)\}/g) || []).length,
    2,
  );
  assert.equal(
    (memberships.match(/avatarSrc=\{getAvatarSrcFromRecord\(account\)\}/g) || []).length,
    4,
  );
});

test("printed report cards share the authorized in-app passport without a blank placeholder", async () => {
  const [source, css] = await Promise.all([
    read("../../src/components/shared/ReportCardPreview.jsx"),
    read("../../src/components/shared/reportCardPreview.css"),
  ]);

  assert.match(source, /reportImageUrl\(card\?\.student_passport_photo_url\)/);
  assert.match(source, /studentPhoto && \(/);
  assert.match(source, /alt="Student passport photograph"/);
  assert.doesNotMatch(source, /Student photo not provided|>No photo<\/div>/);
  assert.match(css, /@media print[\s\S]*?\.report-preview-photo/);
});
