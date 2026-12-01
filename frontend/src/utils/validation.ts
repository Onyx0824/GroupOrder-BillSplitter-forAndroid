type RequiredField = {
  value: string;
  label: string;
};

export function validateRequiredFields(
  fields: RequiredField[],
  isZh: boolean,
): boolean {
  const missingField = fields.find((field) => !field.value.trim());

  if (!missingField) return true;

  alert(
    isZh
      ? `請填寫「${missingField.label}」。`
      : `Please fill in "${missingField.label}".`,
  );

  return false;
}

export function isValidPassword(password: string): boolean {
  return password.length >= 8;
}

// 只留下數字，並把全形數字（中文輸入法常打出來的「１２３」）轉成半形。
// 直接用 /\D/ 過濾的話，全形數字會被當成「非數字」整個刪掉，使用者會以為輸入框壞了。
export function keepDigits(text: string, maxLength: number): string {
  return text
    .replace(/[０-９]/g, (digit) => String.fromCharCode(digit.charCodeAt(0) - 0xfee0))
    .replace(/\D/g, '')
    .slice(0, maxLength);
}