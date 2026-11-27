const timeline = {
  commerce: [
    {
      time: 0,
      text: "Виджет Softline на реальном стенде",
    },
    {
      time: 10.239,
      text: "Запрос 1 · Как юрлицу получить счёт",
    },
    {
      time: 13.73,
      text: "Ожидание ответа ×4,7",
    },
    {
      time: 27.776,
      text: "Запрос 1 · Как юрлицу получить счёт",
    },
    {
      time: 29.256,
      text: "Ответ по базе знаний и ссылка на инструкцию",
    },
    {
      time: 38.026,
      text: "Запрос 2 · MDaemon на пять пользователей",
    },
    {
      time: 41.516,
      text: "Ожидание ответа ×4,7",
    },
    {
      time: 51.622,
      text: "Запрос 2 · MDaemon на пять пользователей",
    },
    {
      time: 53.15,
      text: "Карточка товара, источник и расчёт скидки 5%",
    },
    {
      time: 68.385,
      text: "Проверка цены и вымышленных реквизитов",
    },
    {
      time: 76.647,
      text: "Сформированный PDF коммерческого предложения",
    },
    {
      time: 87.177,
      text: "Клиент подтверждает выбор и получает PDF демосчёта",
    },
    {
      time: 100.946,
      text: "Запрос 3 · Передача вопроса оператору",
    },
    {
      time: 108.211,
      text: "Кабинет оператора · очередь и история обращения",
    },
    {
      time: 119.397,
      text: "Оператор видит требования, выбранный товар и источники",
    },
    {
      time: 124.249,
      text: "Ответ оператора отправляется из кабинета",
    },
    {
      time: 131.325,
      text: "Клиент видит ответ оператора и оценивает результат",
    },
    {
      time: 142.109,
      text: "Кабинет администратора · поиск и источник товара",
    },
    {
      time: 153.731,
      text: "Проверяем статьи и источники в базе знаний",
    },
    {
      time: 158.749,
      text: "Версии каталога и ежедневные обновления",
    },
    {
      time: 163.582,
      text: "Метрики работы поддержки и передачи оператору",
    },
    {
      time: 168.021,
      text: "Управление ИИ · 150 ₽ в сутки и фактические расходы",
    },
  ],
  selection: [
    {
      time: 0,
      text: "Новый виджет на сайте Softline",
    },
    {
      time: 8.161,
      text: "Уточнение задачи без выбранного продукта",
    },
    {
      time: 25.286,
      text: "Пять рабочих ПК, новая лицензия на год",
    },
    {
      time: 34.917,
      text: "Ожидание ответа ×5",
    },
    {
      time: 55.73,
      text: "Пять рабочих ПК, новая лицензия на год",
    },
    {
      time: 69.346,
      text: "Подбор из каталога и подтверждение клиента",
    },
    {
      time: 84.422,
      text: "Кабинет: каталог и база знаний обновляются",
    },
    {
      time: 91.626,
      text: "Кабинет: суточный бюджет и списания",
    },
  ],
  support: [
    {
      time: 0,
      text: "Новый виджет на сайте Softline",
    },
    {
      time: 7.374,
      text: "Вопрос клиента о счёте для юрлица",
    },
    {
      time: 12.567,
      text: "Ожидание ответа ×4",
    },
    {
      time: 18.782,
      text: "Вопрос клиента о счёте для юрлица",
    },
    {
      time: 22.092,
      text: "Ответ по базе знаний со ссылкой",
    },
    {
      time: 32.671,
      text: "Передача вопроса менеджеру",
    },
    {
      time: 39.711,
      text: "Ответ менеджера в том же виджете",
    },
    {
      time: 46.726,
      text: "История доступна после обновления страницы",
    },
  ],
};

function showCaptions() {
  for (const take of document.querySelectorAll("[data-take]")) {
    const video = take.querySelector("video");
    const caption = take.querySelector("[data-caption]");
    const cues = timeline[take.dataset.take];
    if (!video || !caption || !cues?.length) continue;
    const initial = caption.textContent;
    const update = () => {
      const cue = cues.findLast((step) => step.time <= video.currentTime);
      const text = video.ended ? initial : (cue?.text ?? initial);
      if (caption.textContent !== text) caption.textContent = text;
    };
    for (const name of ["play", "timeupdate", "seeked", "ended"]) {
      video.addEventListener(name, update);
    }
  }
}

showCaptions();
