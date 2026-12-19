// Coordinates in points from the top left of the supplied 630 × 990 Form 2.
async function fillFormTwo(source, values) {
  const pdf = await PDFLib.PDFDocument.load(source);
  const pages = pdf.getPages();
  const form = pdf.getForm();
  const font = await pdf.embedFont(PDFLib.StandardFonts.Helvetica);
  function field(key, left, bottom, width, page = 0, height = 15) {
    let text = values[key] || "";
    if (key === "birth") text = text.split("-").reverse().join("/");
    if (/[^ -~\r\n]/.test(text)) {
      throw new RangeError("Use English letters, numbers and standard punctuation in PDF fields.");
    }
    const multiline = height > 20;
    if (!multiline) text = text.replace(/[\r\n]+/g, " ");
    const input = form.createTextField(key);
    if (multiline) input.enableMultiline();
    const box = pages[page].getMediaBox();
    input.addToPage(pages[page], {
      x: box.x + left, y: box.y + box.height - bottom, width, height, borderWidth: 0,
      textColor: PDFLib.rgb(0.05, 0.15, 0.2), font,
    });
    const size = Math.min(10, (width - 6) / font.widthOfTextAtSize(text, 1));
    if (!multiline && size < 7) throw new RangeError("Shorten the entry for " + key + " so it fits on the form.");
    if (multiline && (text.split(/\r?\n/).length > 4 || /\S{34}/.test(text))) {
      throw new RangeError("Shorten the address or use up to four lines with spaces.");
    }
    input.setFontSize(multiline ? 8 : size);
    input.setText(text);
  }
  field("rto", 100, 165, 270);
  field("state", 100, 183, 270);
  field("applicant", 351, 460, 215);
  field("relative", 351, 486, 215);
  field("permanent", 351, 617, 215, 0, 103);
  field("temporary", 351, 643, 215);
  field("duration", 351, 669, 215);
  field("birth", 351, 747, 215);
  field("place", 351, 773, 215);
  field("migration", 351, 813, 215);
  field("education", 351, 839, 215);
  field("markOne", 364, 865, 202);
  field("markTwo", 364, 891, 202);
  for (const [key, bottom] of [
    ["bloodGroup", 88], ["existingLicence", 139], ["previousLicence", 177],
    ["previousLearnerLicence", 253], ["disqualification", 303],
  ]) field(key, 351, bottom, 215, 1);
  field("date", 87, 582, 90, 1);
  form.updateFieldAppearances(font);
  return pdf.save();
}

if (typeof module !== "undefined") module.exports = fillFormTwo;
