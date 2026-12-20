#pragma once
#include <string>
#include <vector>
#include "token.h"


class Tokenizer {
public:
    Tokenizer();
    Tokenizer(const std::string& path);

    void        getNext();
    bool        getAndExpectNext(TokenType tt);
    bool        getAndExpectNext(std::vector<TokenType> tt);
    bool        expectNext(TokenType tt);
    bool        expectNext(std::vector<TokenType> tt);
    bool        expectCurrent(TokenType tt);
    bool        expectCurrent(std::vector<TokenType> tt);
    std::string tokenToString(Token t);
    Token*      peek();
    void        pushTokensAfterCurrent(Tokenizer* l);
    void        pushTokensAt(size_t index, Tokenizer* l);
    std::vector<Token> getTokens();

    Token* currentToken;
    size_t currentTokenIndex = 0;
    
private:
    std::vector<Token> m_tokens;
    std::string        m_source;
    size_t             m_currentCharIndex = 0;
    std::string        m_filePath;
    std::string        m_filePathNoExtension;
    Loc                m_currentLoc;

    void        skipSpaces();
    bool        isIdentStart(char Char);
    bool        isIdent(char Char);
    bool        isEOF();


};
