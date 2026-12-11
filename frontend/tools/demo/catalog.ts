import type { Gender } from './types'
/** Catalogue public relevé sur scartn.shop (noms, tailles, prix, images). `live` = encore en stock sur le site.
 *  Couleurs, genres, coûts d'purchase et quantités : hypothèses de démonstration. */
export interface Cat { name: string; category: string; gender: Gender; color: string; sizes: string[]; price: number; live: boolean; img: string; col: string; w: number }
const F = 'https://cdn.shopify.com/s/files/1/0823/3985/6698/files/'
const A = ['S', 'M', 'L', 'XL']
const c = (name: string, category: string, gender: Gender, color: string, price: number, live: boolean, img: string, col: string, w: number, sizes = A): Cat => ({ name, category, gender, color, sizes, price, live, img: F + img, col, w })
export const CATALOG: Cat[] = [
  c('Henley Set', 'Sets', 'Men', 'Black', 154, true, 'henleyset.png?v=1795971897', 'Black Friday 2026', 5),
  c('Icebreaker Hoodie Light Grey', 'Hoodies', 'Unisex', 'Light grey', 95, true, 'lightgreyhoodie_4f8d4724-082e-483c-b29c-7c525cf4437c.jpg?v=1795367966', 'Ice Cold', 9),
  c('Icebreaker Hoodie Dark Grey', 'Hoodies', 'Unisex', 'Dark grey', 95, false, 'darkgreyhoodie.jpg?v=1794245260', 'Ice Cold', 9),
  c('Ice Cold Hoodie', 'Hoodies', 'Unisex', 'Ice blue', 110, false, 'Sethoodie.jpg?v=1794245649', 'Ice Cold', 6),
  c('Ice Cold Sweatpants', 'Sweatpants', 'Unisex', 'Ice blue', 110, false, 'Setsweatpants.jpg?v=1794245762', 'Ice Cold', 4),
  c('Icebreaker Sweatpants Dark Grey', 'Sweatpants', 'Unisex', 'Dark grey', 110, false, 'darkgreysweatpants.jpg?v=1794245510', 'Ice Cold', 4),
  c('Icebreaker Set', 'Sets', 'Unisex', 'Dark grey', 199, false, 'IcebreakerSET.jpg?v=1794246571', 'Ice Cold', 3),
  c('Cursive Scars Zip-up', 'Zip-ups', 'Unisex', 'Grey', 95, true, 'greyzipup_4cdef9cb-4351-428c-b28d-abe04803dbbd.jpg?v=1794166258', 'Ice Cold', 8),
  c('SCAR Muscle-Fit Henley Shirt', 'T-shirts', 'Men', 'Black', 59, true, 'Artboard_1_7069449e-6a76-478a-b03f-898b3a8d81d8.jpg?v=1793559295', 'Essentials', 12),
  c('SCAR Classics Pack', 'Sets', 'Men', 'Black / Grey', 99, false, 'Artboard2_cd3dbb7e-784c-4a5e-b705-6e677a96d1a9.jpg?v=1790885988', 'Essentials', 4),
  c('Team Scar Sweatpants', 'Sweatpants', 'Unisex', 'Black', 99, true, 'Artboard9.jpg?v=1789319519', 'Bound For Glory', 8),
  c('SCAR Classic V.2 Grey', 'T-shirts', 'Men', 'Grey', 49, true, 'Artboard7.jpg?v=1789319486', 'Essentials', 9),
  c('SCAR Classic V.2 Black', 'T-shirts', 'Men', 'Black', 49, false, 'Artboard6.jpg?v=1789319404', 'Essentials', 10),
  c('Bound For Glory T-shirt (Woman)', 'T-shirts', 'Women', 'Navy', 49, true, 'Artboard4.jpg?v=1789320314', 'Bound For Glory', 4, ['S', 'M']),
  c('Bound For Glory T-shirt (Unisex)', 'T-shirts', 'Unisex', 'Navy', 49, false, 'Artboard2.jpg?v=1789320264', 'Bound For Glory', 6, ['S', 'M', 'L']),
  c('Rebel Energy Pump Cover', 'Pump covers', 'Unisex', 'Black', 62, false, 'Artboard6shop.jpg?v=1781395097', 'Rebel', 4, ['M', 'L', 'XL']),
  c('Rebel Wings Sleeveless Shirt', 'Sleeveless', 'Men', 'Black', 49, true, 'Artboard4shop.jpg?v=1781394991', 'Rebel', 6),
  c('Inner Fight Sleeveless Shirt', 'Sleeveless', 'Men', 'Grey', 49, true, 'Artboard2shop.jpg?v=1781394889', 'Rebel', 5, ['M', 'L', 'XL']),
  c('Athletic Quarter Zip', 'Zip-ups', 'Men', 'Black', 49, true, '9C366823-BE7E-4C67-8EB6-106B8132BD2A.jpg?v=1774025728', 'Athletic Club', 5),
  c('Team Scar Hoodie Grey', 'Hoodies', 'Unisex', 'Grey', 89, false, 'D4E80A4D-5C53-4DDD-8457-D3CF5BD54503.jpg?v=1762535105', 'OG Scar', 3),
  c('Flow Zip-up Hoodie Black', 'Zip-ups', 'Unisex', 'Black', 120, false, 'blackback_64c45891-b784-40a2-a362-e41dfd09112a.jpg?v=1769298581', 'OG Scar', 3),
  c('Spiral Energy Pump Cover', 'Pump covers', 'Unisex', 'Black', 69, false, 'pumpback.jpg?v=1769287858', 'OG Scar', 3),
  c('Phantom Wings Tank', 'Sleeveless', 'Men', 'Black', 49, false, 'E800C532-44AA-4042-B775-D5688B5055BB.jpg?v=1758822167', 'OG Scar', 2),
  c('White Chrome Compression', 'Compression', 'Men', 'White', 79, false, '51421F84-1EB6-4CDF-9CBB-5F34FBC6836B.jpg?v=1741259900', 'Compression', 3),
]
