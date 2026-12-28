DECLARE
 TYPE names_t IS TABLE OF VARCHAR2(100); en names_t:=names_t('Apple','Banana','Mango','Orange','Pomegranate','Grapes','Papaya','Guava','Watermelon','Pineapple','Potato','Tomato','Onion','Carrot','Beans','Cauliflower','Cabbage','Brinjal','Okra','Spinach','Basmati Rice','Sona Masoori Rice','Ragi','Jowar','Whole Wheat','Toor Dal','Moong Dal','Chana Dal','Urad Dal','Rajma','Milk','Curd','Paneer','Butter','Ghee','Bread','Rusk','Cookies','Potato Chips','Mixture','Tea','Coffee','Mango Juice','Lemon Drink','Turmeric Powder','Red Chilli Powder','Coriander Powder','Garam Masala','Sunflower Oil','Coconut Oil','Almonds','Cashews','Raisins','Bath Soap','Shampoo');
 kn names_t:=names_t('ಸೇಬು','ಲೂಗಡ್ಡೆ','ಟೊಮ್ಯಾಟೊ','ಈರುಳ್ಳಿ','ಕ್ಯಾರೆಟ್','ಬೀನ್ಸ್','ಹೂಕೋಸು','ಎಲೆಕೋಸು','ಬದನೆಕಾಯಿ','ಬೆಂಡೆಕಾಯಿ','ಪಾಲಕ್ ಸೊಪ್ಪು,'ಬಾಸ್ಮತಿ ಅಕ್ಕಿ','ಸೋನಾ ಮಸೂರಿ ಅಕ್ಕಿ','ರಾಗಿ','ಜೋಳ','ಗೋಧಿ','ತೊಗರಿ ಬೇಳೆ','ಹೆಸರು ಬೇಳೆ','ಕಡಲೆ ಬೇಳೆ','ಉದ್ದಿನ ಬೇಳೆ','ರಾಜ್ಮಾ','ಹಾಲು','ಮೊಸರು','ಪನೀರ್','ಬೆಣ್ಣೆ','ತುಪ್ಪ','ಬ್ರೆಡ್','ರಸ್ಕ್','ಬಿಸ್ಕತ್ತು','ಆಲೂಗಡ್ಡೆ ಚಿಪ್ಸ್','ಮಿಶ್ರಣ','ಚಹಾ','ಕಾಫಿ','ಮಾವಿನ ರಸ','ನಿಂಬೆ ಪಾನೀಯ','ಅರಿಶಿನ ಪುಡಿ','ಮೆಣಸಿನ ಪುಡಿ','ಕೊತ್ತಂಬರಿ ಪುಡಿ','ಗರಂ ಮಸಾಲೆ','ಸೂರ್ಯಕಾಂತಿ ಎಣ್ಣೆ','ತೆಂಗಿನ ಎಣ್ಣೆ','ಬಾದಾಮಿ','ಗೋಡಂಬಿ','ಒಣದ್ರಾಕ್ಷಿ','ಸ್ನಾನದ ಸಾಬೂನು','ಶಾಂಪೂ');
 variants names_t:=names_t('Value Pack','Family Pack','Daily Pack','Premium Pack','Classic Pack','Fresh Pack','Select Pack','Kitchen Pack','Saver Pack','Mini Pack');
 v_product NUMBER; v_category NUMBER;
BEGIN
 FOR i IN 1..en.COUNT LOOP
  FOR j IN 1..variants.COUNT LOOP
   v_category:=MOD(i-1,11)+1;
   INSERT INTO PRODUCTS(CATEGORY_ID,PRODUCT_NAME_ENGLISH,PRODUCT_NAME_KANNADA,DESCRIPTION,UNIT,PRICE,DISCOUNT_PERCENT,GST_PERCENT,STATUS)
   VALUES(v_category,en(i)||' '||variants(j),kn(i)||' '||j,'Quality grocery demo product','packet',ROUND(18+i*5+j*3,2),MOD(j,4)*2,CASE WHEN v_category IN(10,11) THEN 18 ELSE 5 END,'AVAILABLE') RETURNING PRODUCT_ID INTO v_product;
   INSERT INTO INVENTORY(PRODUCT_ID,AVAILABLE_QUANTITY,MINIMUM_STOCK_LEVEL) VALUES(v_product,25+MOD(i*j,90),10);
  END LOOP;
 END LOOP;
 COMMIT;
END;
/
