// More recipes for the cook-together tests: other dishes, wordings and languages.
import 'package:recipe_book/recipes/cook_plan.dart';

const shakshuka = CookRecipe(
  'שקשוקה',
  [
    '1 בצל',
    '2 פלפלים אדומים',
    '4 עגבניות בשלות',
    '2 שיני שום',
    '2 כפות רסק עגבניות',
    '5 ביצים',
    'כוסברה קצוצה',
  ],
  [
    '1. קוצצים בצל ופלפלים ומטגנים במחבת עד שמזהיבים, כ-8 דקות.',
    '2. מוסיפים שום, עגבניות קצוצות ורסק ומבשלים על אש נמוכה 15 דקות.',
    '3. שוברים את הביצים לתוך הרוטב, מכסים ומבשלים 6 דקות.',
    '4. מפזרים כוסברה ומגישים.',
  ],
  totalTime: '35 דקות',
);

const bolognese = CookRecipe(
  'Spaghetti bolognese',
  [
    '1 onion',
    '1 carrot',
    '1 celery stick',
    '500 g minced beef',
    '1 can tomatoes',
    '400 g spaghetti',
  ],
  [
    'Finely chop the onion, carrot and celery.',
    'Fry the vegetables in a large pan for 5 minutes, then add the beef and brown it.',
    'Add the tomatoes and simmer gently for 45 minutes.',
    'Cook the spaghetti in a pot of salted water for 10 minutes. Drain.',
    'Tips: grate parmesan on top.',
  ],
  totalTime: '1 hour 10 minutes',
);

const stirFry = CookRecipe(
  'Stir-fry',
  [
    '1 red bell pepper',
    '1 broccoli',
    '2 cloves garlic',
    'a thumb of ginger',
    '2 tbsp soy sauce',
  ],
  [
    'Slice the pepper and cut the broccoli into florets.',
    'Stir-fry everything in a hot wok for 6 minutes.',
    'Add soy sauce and serve.',
  ],
);

const salmon = CookRecipe(
  'סלמון בתנור',
  ['4 נתחי סלמון', 'לימון', 'שמיר טרי', 'כף שמן זית'],
  [
    'מניחים את הסלמון בתבנית, סוחטים מעל לימון ומפזרים שמיר קצוץ.',
    'אופים בתנור שחומם ל-200 מעלות 15-18 דקות.',
  ],
);

const couscous = CookRecipe(
  'קוסקוס ירקות',
  ['2 קישואים', '2 גזרים', 'רבע דלעת', '1 בצל', 'כוס קוסקוס'],
  [
    'חותכים את כל הירקות לקוביות גדולות.',
    'מבשלים את הירקות בסיר עם מים ותבלינים 40 דקות.',
    'שופכים מים רותחים על הקוסקוס, מכסים ומחכים 10 דקות.',
  ],
  totalTime: 'שעה',
);

const bananaBread = CookRecipe(
  'Banana bread',
  ['3 ripe bananas', '2 eggs', '250 g flour', '100 g butter'],
  [
    'Heat the oven to 180°.',
    'Mash the bananas, mix in the eggs, butter and flour.',
    'Pour into a loaf tin and bake for 50-55 minutes.',
    'Leave to cool for 15 minutes before slicing.',
  ],
  totalTime: '1 hour 15 minutes',
);

const plov = CookRecipe(
  'Плов',
  [
    '2 луковицы',
    '3 моркови',
    '500 г баранины',
    '2 стакана риса',
    '1 головка чеснока',
  ],
  [
    'Нарежьте лук полукольцами, морковь соломкой.',
    'Обжарьте мясо с луком 10 минут, добавьте морковь.',
    'Засыпьте рис, залейте водой, воткните чеснок и тушите 40 минут.',
  ],
  totalTime: '1,5 часа',
);

const pancakes = CookRecipe(
  'Pancakes',
  ['2 eggs', '1 cup milk', '1 cup flour'],
  [
    'Whisk everything into a batter.',
    'Fry small rounds in a pan, 2 minutes a side.',
  ],
);

const mash = CookRecipe(
  'פירה',
  ['1 ק"ג תפוחי אדמה', '50 גרם חמאה', 'חצי כוס חלב'],
  [
    'קולפים את תפוחי האדמה וחותכים לרבעים.',
    'מבשלים במים רותחים 20 דקות, עד שרכים.',
    'מסננים, מוסיפים חמאה וחלב ומועכים.',
  ],
);

const ratatouille = CookRecipe(
  'ראטטוי',
  ['חציל', '2 קישואים', '2 פלפלים צהובים', '3 עגבניות', 'בצל'],
  [
    'פורסים את כל הירקות לפרוסות דקות.',
    'מסדרים בתבנית לסירוגין, מזלפים שמן זית.',
    'אופים בתנור 190 מעלות כשעה.',
  ],
);

const morePool = [
  shakshuka,
  bolognese,
  stirFry,
  salmon,
  couscous,
  bananaBread,
  plov,
  pancakes,
  mash,
  ratatouille,
];
