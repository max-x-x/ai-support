const timeline = {
  commerce: [
    {
      time: 0,
      text: "Новый виджет на сайте Softline",
    },
    {
      time: 8.688,
      text: "Запрос конкретной лицензии и скидки 5%",
    },
    {
      time: 13.133,
      text: "Ожидание ответа ×4",
    },
    {
      time: 22.418,
      text: "Запрос конкретной лицензии и скидки 5%",
    },
    {
      time: 24.444,
      text: "Карточка товара и цена со скидкой",
    },
    {
      time: 34.762,
      text: "Проверка условий и демореквизитов",
    },
    {
      time: 39.513,
      text: "Готовый PDF коммерческого предложения",
    },
    {
      time: 50.723,
      text: "Подтверждение клиента и PDF демосчёта",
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
