// The fictional numbers used by the demo seed (backend/app/seed.py).
const TEST_PHONE = /^9190000000(0[1-9]|1[0-2])$/;

/** Shown in demo mode. Never claims "test numbers" when a real-looking number is involved. */
export default function DemoNotice({ demo, phones }) {
  if (!demo || phones.length === 0) return null;
  if (phones.every((phone) => TEST_PHONE.test(phone))) {
    return <p className="demo-notice">Demo preview — test numbers only</p>;
  }
  return (
    <p className="demo-notice real">
      Demo voice mode, but not every number here is a test number. WhatsApp will message a real person.
    </p>
  );
}
