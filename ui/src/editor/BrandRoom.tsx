import { useRef, useState } from "react";
import { api, netError, type ApiErrorBody, type Brand } from "../api";

/** Name, logo and colour, used in every video. It saves by itself. */
export default function MyBrand({ brand, onSaved, onError }: { brand: Brand; onSaved: (b: Brand) => void; onError: (e: ApiErrorBody | null) => void }) {
  const [f, setF] = useState(() => ({ ...brand, words: brand.words.join(", ") }));
  const [key, setKey] = useState("");
  const [saved, setSaved] = useState(false);
  const timer = useRef(0);
  const save = (p: Promise<Brand>) =>
    p
      .then((b) => {
        onSaved(b);
        onError(null);
        setSaved(true);
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setSaved(false), 2500);
      })
      .catch((e) => onError(netError(e)));
  type Text = "name" | "handle" | "ending" | "words" | "music";
  const was = { ...brand, words: brand.words.join(", ") };
  const field = (k: Text, label: string, hint: string, placeholder = "") => (
    <label className="block">
      <span className="font-semibold">{label}</span>
      <input className="field mt-1.5" name={k} autoComplete="off" spellCheck={k === "ending"} data-testid={`brand-${k}`} value={f[k]} placeholder={placeholder} onChange={(e) => setF({ ...f, [k]: e.target.value })} onBlur={() => f[k] !== was[k] && save(api.saveBrand({ [k]: f[k] }))} />
      <span className="mt-1 block text-[15px] text-soft">{hint}</span>
    </label>
  );
  return (
    <section className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]" aria-labelledby="brand-h">
      <div className="min-w-0 rounded-[28px] bg-white p-6 lg:p-8">
        <div className="flex items-baseline justify-between gap-4">
          <h2 id="brand-h" className="display text-[clamp(32px,3.4vw,46px)]">My brand</h2>
          <span role="status" className="font-semibold">{saved && <span className="come inline-block">Saved</span>}</span>
        </div>
        <p className="mt-2 text-soft">Set this once. Every video uses it, and it saves by itself.</p>
        <div className="mt-7 grid grid-cols-[minmax(0,1fr)] gap-6">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 sm:grid-cols-2">
            {field("name", "Channel name", "Shown on the end screen.")}
            {field("handle", "Handle", "", "@yourname")}
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 sm:grid-cols-2">
            <LogoBox which="light" brand={brand} save={save} label="Logo" hint="For light backgrounds." />
            <LogoBox which="dark" brand={brand} save={save} label="White logo" hint="For dark backgrounds, if you have one." />
          </div>
          {field("ending", "Last words on screen", "What the end screen asks people to do.", "Subscribe for more on AI")}
          <div className="flex flex-wrap items-end gap-6">
            <label className="block">
              <span className="font-semibold">Colour</span>
              <input type="color" data-testid="brand-accent" className="mt-1.5 block h-12 w-24 cursor-pointer rounded-xl border-2 border-line bg-white p-1" value={f.accent} onChange={(e) => setF({ ...f, accent: e.target.value })} onBlur={() => f.accent !== brand.accent && save(api.saveBrand({ accent: f.accent }))} />
            </label>
            <fieldset>
              <legend className="font-semibold">Background of graphics</legend>
              <div className="mt-1.5 flex gap-2">
                {(["light", "dark"] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={f.mode === m} className={`btn press h-12 ${f.mode === m ? "border-ink bg-ink text-white hover:bg-ink" : "border-line"}`} onClick={() => (setF({ ...f, mode: m }), save(api.saveBrand({ mode: m })))}>
                    {m === "light" ? "Light" : "Dark"}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>
        </div>
      </div>
      <div className="min-w-0 lg:sticky lg:top-4">
        <Sample f={f} brand={brand} />
        <div className="mt-6 grid gap-6 rounded-[28px] bg-white p-6 lg:p-8">
          {field("words", "Words to spell right", "Names and terms you say, with commas between them.", "ChatGPT, RAG, n8n")}
          {field("music", "Music folder", "A folder with songs you are allowed to use.", "C:\\Users\\You\\Music\\For videos")}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              save(api.saveBrand({ stock_key: key }).then((x) => (setKey(""), x)));
            }}
          >
            <label className="block">
              <span className="font-semibold">Pexels key, for free stock clips</span>
              <span className="mt-1.5 flex gap-2">
                <input type="password" autoComplete="off" data-testid="brand-key" className="field" value={key} placeholder={brand.stock_key ? "Saved. Paste a new one to replace it" : "Paste your key"} onChange={(e) => setKey(e.target.value)} />
                <button type="submit" className="btn press h-auto shrink-0" disabled={!key.trim()}>Save</button>
              </span>
            </label>
            <p className="mt-1 text-[15px] text-soft">
              Free from <a className="link" href="https://www.pexels.com/api/" target="_blank" rel="noreferrer">pexels.com/api</a>. It stays on this laptop.
            </p>
          </form>
        </div>
      </div>
    </section>
  );
}

/** Your name, words and colour together, changing while you type. */
function Sample({ f, brand }: { f: { name: string; handle: string; ending: string; accent: string; mode: "light" | "dark" }; brand: Brand }) {
  const dark = f.mode === "dark";
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(f.accent.slice(i, i + 2), 16) || 0);
  const onAccent = 0.3 * r + 0.59 * g + 0.11 * b > 150 ? "#14161c" : "#ffffff";
  const which = dark && brand.logos.dark ? "dark" : brand.logos.light ? "light" : "dark";
  const logo = brand.logos[which];
  return (
    <figure>
      <div className="grid aspect-video content-center justify-items-center gap-[4%] overflow-hidden rounded-[20px] p-[6%] text-center transition-colors duration-300" style={{ background: dark ? "#171b24" : "#eef0f5", color: dark ? "#f4f6fa" : "#14161c" }}>
        {logo > 0 && <img src={api.logoUrl(which, logo)} alt="" className="h-[clamp(44px,6vw,92px)] w-auto max-w-[40%] rounded-xl object-contain" />}
        <p className="display max-w-full text-[clamp(26px,3.6vw,56px)] [overflow-wrap:anywhere]">{f.name || "Your channel"}</p>
        <p className="max-w-full rounded-full px-[1.1em] py-[.45em] text-[clamp(15px,1.4vw,21px)] font-semibold transition-colors duration-300 [overflow-wrap:anywhere]" style={{ background: f.accent, color: onAccent }}>{f.ending || "Subscribe for more"}</p>
        {f.handle && <p className="max-w-full truncate text-[clamp(14px,1.2vw,18px)]">{f.handle}</p>}
      </div>
      <figcaption className="mt-2.5">Your name, words and colour together. The real screens are designed new for each video.</figcaption>
    </figure>
  );
}

function LogoBox({ which, brand, save, label, hint }: { which: "light" | "dark"; brand: Brand; save: (p: Promise<Brand>) => void; label: string; hint: string }) {
  const input = useRef<HTMLInputElement>(null);
  const v = brand.logos[which];
  const take = (file: File | undefined) => {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    save(api.saveLogo(which, fd));
  };
  return (
    <div>
      <span className="font-semibold">{label}</span>
      <button type="button" data-testid={`logo-${which}`} onClick={() => input.current?.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => (e.preventDefault(), take(e.dataTransfer.files[0]))}
        className={`mt-1.5 grid h-28 w-full place-items-center overflow-hidden rounded-xl border-2 border-dashed p-3 ${which === "dark" ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-soft"}`}>
        {v ? <img src={api.logoUrl(which, v)} alt={`Your ${label.toLowerCase()}`} className="max-h-20 max-w-full object-contain" /> : "Drop or choose a picture"}
      </button>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" aria-label={`Choose ${label.toLowerCase()}`} onChange={(e) => (take(e.target.files?.[0]), (e.target.value = ""))} />
      <p className="mt-1 text-[15px] text-soft">
        {hint}
        {v > 0 && <> <button type="button" className="link" onClick={() => save(api.dropLogo(which))}>Remove</button></>}
      </p>
    </div>
  );
}
