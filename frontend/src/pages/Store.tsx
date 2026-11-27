import { useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  CircleHelp,
  MessageCircle,
  MessagesSquare,
  Monitor,
  Package,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Logo } from "../components/ui";
import { ClientChat } from "../components/ClientChat";

export function Store() {
  const [open, setOpen] = useState(false),
    [prefill, setPrefill] = useState("");
  const start = (text = "") => {
    opener.current = document.activeElement as HTMLElement | null;
    setPrefill(text);
    setOpen(true);
  };
  const opener = useRef<HTMLElement | null>(null);
  return (
    <div className="store">
      <div className="store-top">
        <span>Софтлайн Решения</span>
        <span>Технологии для вашего бизнеса</span>
        <a href="/admin">
          Кабинет менеджера <ArrowUpRight size={13} />
        </a>
      </div>
      <header className="store-header">
        <a href="/" aria-label="Главная">
          <Logo />
        </a>
        <div className="store-nav">
          <span>Программное обеспечение</span>
          <span>IT-услуги</span>
          <span>Помощь с выбором</span>
        </div>
        <button className="button secondary" onClick={() => start()}>
          <MessageCircle size={17} /> Задать вопрос
        </button>
      </header>
      <main className="store-main">
        <div className="breadcrumb">
          Главная <ChevronRight size={12} /> Поддержка
        </div>
        <section className="hero">
          <div className="hero-copy">
            <div className="eyebrow">
              <span /> ВАШ ПАРТНЁР В МИРЕ IT
            </div>
            <h1>
              Технологий много.
              <br />
              Решение — <em>ваше.</em>
            </h1>
            <p>
              Подберём программное обеспечение под задачи бизнеса. Поможем с
              лицензиями, версиями и деталями заказа.
            </p>
            <button className="button primary large" onClick={() => start()}>
              Обсудить задачу <ArrowUpRight size={18} />
            </button>
            <div className="hero-note">
              <ShieldCheck size={16} /> Консультация команды Softline
            </div>
          </div>
          <div className="hero-art" aria-hidden="true">
            <div className="art-grid" />
            <div className="art-label">ЛЮДИ. ЗАДАЧИ. РЕШЕНИЯ.</div>
            <div className="art-orbit orbit-one" />
            <div className="art-orbit orbit-two" />
            <div className="art-tile tile-one">
              <Monitor size={35} />
              <span>Бизнес</span>
            </div>
            <div className="art-tile tile-two">
              <ShieldCheck size={35} />
              <span>Защита</span>
            </div>
            <div className="art-tile tile-three">
              <MessagesSquare size={38} />
              <span>Связь</span>
            </div>
            <div className="art-caption">
              <span>
                IT начинается
                <br />с диалога
              </span>
              <ArrowUpRight size={28} />
            </div>
          </div>
        </section>
        <section className="help-section">
          <div className="section-heading">
            <div className="eyebrow">ПРОСТО НАЧНИТЕ РАЗГОВОР</div>
            <h2>С чем вам помочь?</h2>
            <p>Расскажите о задаче — вместе найдём следующий шаг.</p>
          </div>
          <div className="help-cards">
            {[
              {
                icon: Package,
                title: "Я знаю, что мне нужно",
                text: "Уточним версию, тип лицензии и условия покупки.",
                prompt: "Здравствуйте! Хочу уточнить условия покупки продукта.",
              },
              {
                icon: Monitor,
                title: "Помогите выбрать",
                text: "Обсудим требования и подходящие для бизнеса решения.",
                prompt:
                  "Здравствуйте! Помогите подобрать решение для моей задачи.",
              },
              {
                icon: CircleHelp,
                title: "Вопрос по заказу",
                text: "Разберёмся с оформлением, оплатой и получением.",
                prompt: "Здравствуйте! У меня вопрос по оформлению заказа.",
              },
            ].map(({ icon: Icon, title, text, prompt }, i) => (
              <button
                className="help-card"
                key={title}
                onClick={() => start(prompt)}
              >
                <div className="card-top">
                  <Icon size={25} />
                  <span>0{i + 1}</span>
                </div>
                <h3>{title}</h3>
                <p>{text}</p>
                <span className="card-link">
                  Написать нам <ArrowRight size={17} />
                </span>
              </button>
            ))}
          </div>
        </section>
        <div className="service-strip">
          <span>
            <Users size={20} /> Отвечает специалист
          </span>
          <span>
            <MessagesSquare size={20} /> История диалога под рукой
          </span>
          <span>
            <ShieldCheck size={20} /> Внимание к вашим задачам
          </span>
        </div>
      </main>
      <footer className="store-footer">
        <Logo />
        <span>© {new Date().getFullYear()} Софтлайн Решения</span>
        <span className="demo-label">Демонстрационный стенд</span>
      </footer>
      {open ? (
        <ClientChat
          onClose={() => {
            setOpen(false);
            requestAnimationFrame(() => {
              if (opener.current?.isConnected) opener.current.focus();
              else
                document
                  .querySelector<HTMLButtonElement>(".chat-launcher")
                  ?.focus();
            });
          }}
          prefill={prefill}
        />
      ) : (
        <button className="chat-launcher" onClick={() => start()}>
          <MessageCircle size={22} />
          <span>Как можем помочь?</span>
          <span className="launcher-dot" />
        </button>
      )}
    </div>
  );
}
