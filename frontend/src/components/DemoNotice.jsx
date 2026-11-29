import { useUi } from "../i18n/UiLanguage.jsx";

// The fictional numbers used by the demo seed (backend/app/seed.py).
const TEST_PHONE = /^9190000000(0[1-9]|1[0-2])$/;

/** Shown in demo mode. Never claims "test numbers" when a real-looking number is involved. */
export default function DemoNotice({ demo, phones }) {
  const { t } = useUi();
  if (!demo || phones.length === 0) return null;
  if (phones.every((phone) => TEST_PHONE.test(phone))) {
    return <p className="demo-notice">{t("notice.test")}</p>;
  }
  return (
    <p className="demo-notice real">
      {t("notice.real")}
    </p>
  );
}
